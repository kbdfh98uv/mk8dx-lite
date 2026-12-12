// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <array>
#include <bit>
#include <bitset>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <random>
#include <unordered_set>
#include <vector>
using u32=uint32_t; using s32=int32_t; using u64=uint64_t;
using VkFormat=u32;
constexpr VkFormat VK_FORMAT_UNDEFINED=0, VK_FORMAT_R32G32B32A32_SFLOAT=100;
constexpr u32 VK_VERTEX_INPUT_RATE_VERTEX=0,VK_VERTEX_INPUT_RATE_INSTANCE=1;
struct VkVertexInputAttributeDescription {u32 location,binding,format,offset; bool operator==(const VkVertexInputAttributeDescription&) const=default;};
struct VkVertexInputBindingDescription {u32 binding,stride,inputRate; bool operator==(const VkVertexInputBindingDescription&) const=default;};
namespace Shader {enum class Stage {VertexB,Fragment};}
struct Loads {std::bitset<512> mask; bool Generic(size_t i) const {for(size_t j=0;j<4;j++) if(mask[32+4*i+j])return true;return false;}};
namespace Shader { using VaryingState = ::Loads; }
/* EXACT_VERTEX_MASK */
struct ProgramEntry {struct Stage {Shader::Stage stage=Shader::Stage::VertexB; u64 data=0; struct {Loads loads;} info; u32 vertex_inputs=0;};};
struct DrawState {std::vector<u32> attribs,streams;};
struct Backend {
    static VkFormat MapVertexFormat(u32 v) {return v==0||v>128 ? 0 : v;}
/* EXACT_LAYOUT */
/* EXACT_BITMAP */
/* EXACT_SETTLE */
    VertexLayout draw_layout;
    std::array<VertexLayoutEntry,64> vertex_layout_cache;
};
int main(){
    Backend b; std::mt19937 rng(1234);
    std::vector<ProgramEntry::Stage> programs(16);
    std::vector<DrawState> states(32);
    for(size_t i=0;i<programs.size();++i){
        auto& p=programs[i]; p.data=i*256;
        for(size_t j=0;j<32;++j)if(rng()%3==0)p.info.loads.mask.set(32+j*4+rng()%4);
        p.vertex_inputs=VertexInputMask(p.info.loads);
    }
    for(auto& s:states){
        s.attribs.resize(32);s.streams.resize(32);
        for(auto& a:s.attribs)a=(rng()%32)|((rng()%1024)<<7)|((rng()%150)<<21);
        for(auto& w:s.streams)w=rng()%64;
    }
    Backend::VertexLayout ref;
    auto check=[&](const auto& p,const auto& st){
        Backend::ComputeVertexLayoutInto(p,st,ref);
        const auto& got=b.CachedVertexLayout(p,st);
        assert(got.attrs==ref.attrs&&got.binds==ref.binds&&got.streams==ref.streams);
    };
    for(int pass=0;pass<2;++pass)for(int i=0;i<100000;++i)check(programs[i%16],states[(i/16)%32]);
    for(int i=0;i<10000;++i){
        auto p=programs[rng()%16];auto st=states[rng()%32];
        p.info.loads.mask.flip(32+rng()%128);st.attribs.resize(rng()%40);st.streams.resize(rng()%40);
        p.vertex_inputs=VertexInputMask(p.info.loads);
        if(i%7==0)p.stage=Shader::Stage::Fragment;
        check(p,st);
    }
    std::vector<u32> ids(1u<<20);
    for(u32 i=0;i<ids.size();++i)ids[i]=i;
    std::shuffle(ids.begin(),ids.end(),rng);
    Backend::TextureIdSet bitmap;
    for(auto id:ids)assert(bitmap.Insert(id));
    for(auto id:ids)assert(!bitmap.Insert(id));
    for(auto n:{10u,100u,1000u,10000u}){
        Backend::TextureIdSet trial;
        std::unordered_set<u32> oracle;
        for(unsigned i=0;i<n;++i){u32 id=rng()&0xfffff;assert(trial.Insert(id)==oracle.insert(id).second);}
    }
    for(u32 n=0;n<=30;++n)for(bool found:{false,true})for(bool always:{false,true})for(bool enabled:{false,true})
        assert(Backend::RemainingPrebuildFrames(n,found,always,enabled)==(enabled&&!found&&!always?std::min(n,1u):n));
    for(bool enabled:{false,true}){
        u32 left=0,walks=0;bool missed=false;
        for(int f=0;f<100;++f){
            if(f==0||f==70||missed)left=30;
            missed=false;
            if(left){--left;++walks;left=Backend::RemainingPrebuildFrames(left,false,false,enabled);}
            if(f==50)missed=true;
        }
        assert(walks==(enabled?6u:79u));
    }
    std::cout<<"PASS exact layout cache, texture ID bitmap and prebuild budget\n";
}
