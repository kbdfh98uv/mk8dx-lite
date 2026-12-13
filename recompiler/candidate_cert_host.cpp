// SPDX-License-Identifier: GPL-3.0-or-later
// Native-only verification host for the ABI6 candidate boundary. The caller
// retains the libraries and text buffers. This host intentionally owns only
// immutable coherent RAM and a fault mailbox, not a Horizon kernel/devices.
#include "candidate_abi.h"
#include "../runtime/kart_runtime/system_event_host.h"
#include <cstring>
#include <new>
#include <memory>

using KartRecompiler::CandidateAbi;
using KartRecompiler::CandidateExports;
using KartRecompiler::CandidateModule;
using KartRuntime::GuestContextView;
using KartRuntime::RecompHostMem;
using E=KartRuntime::SystemEventHost;
using D=KartRuntime::AotDispatch;
#define API extern "C" __attribute__((visibility("default")))

struct ModuleInput {
    unsigned slot;
    uint64_t base,size,text_offset,text_size,entry;
    const uint8_t* text;
    CandidateExports exports;
};
struct FaultOutput {
    unsigned kind,op;
    uint64_t pc;
    uint32_t word;
    uint64_t address;
};
// One instruction, one synthetic data cell. The text guard and SE1 mailbox
// remain those of the negotiated session. No actual guest memory is writable.
struct AtomicProbe {
    uint64_t address, value;
    unsigned mode, operation, width, calls;
};
struct Session {
    AtomicProbe* probe=nullptr;
    static bool Access(Session& s, unsigned op, uint64_t address, unsigned size) noexcept {
        auto& p=*s.probe;
        p.operation=op;
        p.address=address;
        p.width=size;
        if(++p.calls!=1 || (size!=1 && size!=2 && size!=4 && size!=8)) {
            s.ctx->halted=2;
            return false;
        }
        if(p.mode!=2)return true;
        const auto word=static_cast<uint32_t>(Read(&s,s.ctx->pc,0));
        const auto operation=static_cast<E::Operation>(op);
        const auto fault=op<10
            ? s.events.RecordExclusiveFault(E::FaultKind::Permission,operation,s.ctx->pc,word,address)
            : s.events.RecordDataFault(E::FaultKind::Permission,operation,s.ctx->pc,word,address);
        s.ctx->halted=fault==E::Status::FaultQueued ? E::FaultHalt : 2;
        return false;
    }
    static uint64_t Mask(unsigned size) noexcept {return UINT64_MAX >> (64-size*8);}
    static uint64_t ExclusiveLoad(void* raw,uint64_t addr,uint32_t size) noexcept {
        auto& s=*static_cast<Session*>(raw);
        return Access(s,8,addr,size) ? s.probe->value & Mask(size) : 0;
    }
    static uint32_t ExclusiveStore(void* raw,uint64_t addr,uint32_t size,uint64_t value) noexcept {
        auto& s=*static_cast<Session*>(raw);
        if(!Access(s,9,addr,size) || s.probe->mode==1)return 1;
        s.probe->value=value & Mask(size);
        return 0;
    }
    static void Store(void* raw,uint64_t addr,uint32_t size,uint64_t value) noexcept {
        auto& s=*static_cast<Session*>(raw);
        if(Access(s,11,addr,size))s.probe->value=value & Mask(size);
    }
    static void Clear(void* raw) noexcept {
        auto& p=*static_cast<Session*>(raw)->probe;
        ++p.calls;
        p.operation=12; // fixture tag only
    }
    struct Text {uint64_t begin,size;const uint8_t* bytes;};
    std::array<Text,D::MaxModules> text{};
    size_t count=0;
    GuestContextView* ctx=nullptr;
    CandidateAbi abi;
    RecompHostMem mem{};
    E events{E::Backend{this,Barrier,Cache}};
    Session(){mem.user=this;mem.load=Read;mem.read_cntpct=Counter;}
    const Text* Find(uint64_t address,uint64_t size) const noexcept {
        for(size_t i=0;i<count;++i){const auto& t=text[i];
            if(address>=t.begin&&size<=t.size&&address-t.begin<=t.size-size)return &t;
        }return nullptr;
    }
    static uint64_t Read(void* raw,uint64_t address,uint32_t size) noexcept {
        auto& s=*static_cast<Session*>(raw);
        if(size && s.probe)return Access(s,10,address,size) ? s.probe->value & Mask(size) : 0;
        if(size||(address&3)){if(s.ctx)s.ctx->halted=2;return 0;}
        const auto* t=s.Find(address,4);if(!t)return 0;
        uint32_t word;std::memcpy(&word,t->bytes+(address-t->begin),4);
        return (uint64_t{1}<<32)|word;
    }
    static uint64_t Counter(void*) noexcept {return UINT64_C(0x123456789abcdef);}
    // Immutable text, synchronous ordinary RAM, no aliases or device work.
    // This is a verification backend, not a general memory/cache model.
    static bool Barrier(void*,E::Operation) noexcept {return true;}
    static E::CacheResult Cache(void* raw,E::Operation,uint64_t address,uint64_t) noexcept {
        return static_cast<Session*>(raw)->Find(address,1)?E::CacheResult::Completed:E::CacheResult::TranslationFault;
    }
    static unsigned Event(void* raw,unsigned op,uint64_t pc,uint32_t word,uint64_t address) noexcept {
        return static_cast<unsigned>(static_cast<Session*>(raw)->events.Dispatch(op,pc,word,address));
    }
    ~Session(){abi.Retire();}
};
API Session* kart_candidate_cert_prepare_v1(const ModuleInput* inputs,size_t count,unsigned expected,
                    unsigned features,unsigned* status){
    if(!status)return nullptr;
    *status=static_cast<unsigned>(CandidateAbi::Setup::Inventory);
    if(!inputs||!count||count>D::MaxModules||expected>D::AllModules)return nullptr;
    auto session=std::unique_ptr<Session>(new(std::nothrow) Session);
    if(!session)return nullptr;
    constexpr std::array<std::string_view,D::MaxModules> names{
        "rtld","main","subsdk0","subsdk1","subsdk2","subsdk3","subsdk4","subsdk5",
        "subsdk6","subsdk7","subsdk8","subsdk9","sdk"};
    std::array<CandidateModule,D::MaxModules> modules{};
    for(size_t i=0;i<count;++i){const auto& x=inputs[i];
        if(x.slot>=names.size()||!x.text||!x.text_size||x.text_size>SIZE_MAX||
           x.text_offset>UINT64_MAX-x.base)return nullptr;
        modules[i]={{names[x.slot],x.base,x.size,x.text_offset,x.text_size,x.entry},
                    std::span(x.text,static_cast<size_t>(x.text_size)),x.exports};
        session->text[i]={x.base+x.text_offset,x.text_size,x.text};
    }
    session->count=count;
    const auto result=session->abi.Prepare(std::span(modules.data(),count),static_cast<D::ModuleMask>(expected),
                      {CandidateAbi::Known,UINT64_C(0x8444c004),Session::Event},features);
    *status=static_cast<unsigned>(result);
    if(result!=CandidateAbi::Setup::Ready)return nullptr;
    return session.release();
}
API void kart_candidate_cert_retire_v1(Session* s){delete s;}
API unsigned kart_candidate_cert_lookup_v1(Session* s,uint64_t pc){
    return s&&s->abi.Resolve(pc).status==D::Status::Found;
}
// 0 budget exhausted, 1 missing target, 2 precise event, 3 rejected native
// operation, 4 invalid setup/no progress, 5 supervisor call (not serviced).
API unsigned kart_candidate_cert_run_v1(Session* s,GuestContextView* ctx,FaultOutput* fault){
    if(!s||!ctx||!fault||s->ctx||ctx->host_mem||ctx->halted||ctx->chain_budget<0||s->events.Pending())return 4;
    *fault={};s->ctx=ctx;ctx->host_mem=&s->mem;
    const auto finish=[&](unsigned status){ctx->host_mem=nullptr;s->ctx=nullptr;return status;};
    while(ctx->chain_budget>0){
        if(ctx->pending_svc!=UINT64_MAX)return finish(5);
        auto target=s->abi.Resolve(ctx->pc);
        if(target.status!=D::Status::Found)return finish(1);
        const int old=ctx->chain_budget;
        target.slice(ctx);
        if(ctx->halted==E::FaultHalt){
            const auto event=s->events.Take();
            if(!event||event->pc!=ctx->pc)return finish(4);
            *fault={static_cast<unsigned>(event->kind),static_cast<unsigned>(event->operation),event->pc,event->word,event->address};
            return finish(2);
        }
        if(ctx->halted)return finish(3);
        if(s->events.Pending()||ctx->chain_budget>=old||ctx->chain_budget<0)return finish(4);
        if(ctx->pending_svc!=UINT64_MAX)return finish(5);
    }
    return finish(0);
}

// mode 0: success, 1: lost reservation, 2: permission fault.
API unsigned kart_candidate_cert_atomic_v1(Session* s,GuestContextView* ctx,
                                            FaultOutput* fault,AtomicProbe* probe) {
    if(!s || !ctx || !probe || s->probe || s->ctx || probe->mode>2 ||
       probe->calls || ctx->chain_budget!=1)return 4;
    const auto saved=s->mem;
    s->probe=probe;
    s->mem.store=Session::Store;
    s->mem.excl_load=Session::ExclusiveLoad;
    s->mem.excl_store=Session::ExclusiveStore;
    s->mem.clear_excl=Session::Clear;
    const auto result=kart_candidate_cert_run_v1(s,ctx,fault);
    s->mem=saved;
    s->probe=nullptr;
    return result;
}
