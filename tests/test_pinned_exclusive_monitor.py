#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile the exact patched monitor against an isolated atomic-memory test double.

This exercises reservation bookkeeping and real host thread contention, not
the complete engine memory implementation. The engine boot test is separate.
"""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

TYPES = '''
#pragma once
#include <array>
#include <cstdint>
using u8=std::uint8_t;
using u16=std::uint16_t;
using u32=std::uint32_t;
using u64=std::uint64_t;
using VAddr=u64;
using u128=std::array<u64,2>;
'''
MEMORY = '''
#pragma once
#include "common/common_types.h"
#include "kart_runtime/reservation_journal.h"
#include <cassert>
#include <cstring>
#include <mutex>
namespace Core::Memory {
class Memory {
    alignas(64) std::array<u8,256> bytes{};
    std::mutex lock;
    template<class T> T Read(VAddr a) {
        a%=bytes.size(); std::scoped_lock g(lock); assert(a+sizeof(T)<=bytes.size());
        T v{}; std::memcpy(&v,bytes.data()+a,sizeof(T)); return v;
    }
    template<class T> bool Compare(VAddr a,T value,T expected) {
        auto journal=KartRuntime::ReservationJournal::Process().Acquire();
        a%=bytes.size(); std::scoped_lock g(lock); assert(a+sizeof(T)<=bytes.size());
        T v{}; std::memcpy(&v,bytes.data()+a,sizeof(T));
        if(v!=expected)return false;
        std::memcpy(bytes.data()+a,&value,sizeof(T));journal.RecordWrite(bytes.data()+a,sizeof(T));return true;
    }
    template<class T> void Write(VAddr a,T v) {
        auto journal=KartRuntime::ReservationJournal::Process().Acquire();
        a%=bytes.size();std::scoped_lock g(lock);assert(a+sizeof(T)<=bytes.size());
        std::memcpy(bytes.data()+a,&v,sizeof(T));journal.RecordWrite(bytes.data()+a,sizeof(T));
    }
public:
    const u8* GetPointer(VAddr a) const{return bytes.data()+a%bytes.size();}
    bool ReadReserved(VAddr a,std::size_t size,void* out,KartRuntime::ReservationJournal::Stamp& stamp) {
        auto journal=KartRuntime::ReservationJournal::Process().Acquire();
        a%=bytes.size();std::scoped_lock g(lock);assert(a+size<=bytes.size());
        std::memcpy(out,bytes.data()+a,size);
        stamp=journal.Capture(reinterpret_cast<uintptr_t>(bytes.data()+a));return true;
    }
    bool WriteReserved(VAddr a,std::size_t size,const void* v,const void* expected,KartRuntime::ReservationJournal::Stamp stamp) {
        auto journal=KartRuntime::ReservationJournal::Process().Acquire();
        a%=bytes.size();std::scoped_lock g(lock);assert(a+size<=bytes.size());
        if(!journal.Matches(stamp,reinterpret_cast<uintptr_t>(bytes.data()+a))||
           std::memcmp(bytes.data()+a,expected,size)!=0)return false;
        std::memcpy(bytes.data()+a,v,size);journal.RecordWrite(bytes.data()+a,size);return true;
    }
    void Write8(VAddr a,u8 v){Write(a,v);}
    void Write16(VAddr a,u16 v){Write(a,v);}
    void Write32(VAddr a,u32 v){Write(a,v);}
    void Write64(VAddr a,u64 v){Write(a,v);}
    u8 Read8(VAddr a){return Read<u8>(a);}
    u16 Read16(VAddr a){return Read<u16>(a);}
    u32 Read32(VAddr a){return Read<u32>(a);}
    u64 Read64(VAddr a){return Read<u64>(a);}
    bool WriteExclusive8(VAddr a,u8 v,u8 e){return Compare(a,v,e);}
    bool WriteExclusive16(VAddr a,u16 v,u16 e){return Compare(a,v,e);}
    bool WriteExclusive32(VAddr a,u32 v,u32 e){return Compare(a,v,e);}
    bool WriteExclusive64(VAddr a,u64 v,u64 e){return Compare(a,v,e);}
    bool WriteExclusive128(VAddr a,u128 v,u128 e){return Compare(a,v,e);}
};
}
'''
TEST = '''
#include "core/arm/standalone_exclusive_monitor.h"
#include "core/memory.h"
#include <atomic>
#include <barrier>
#include <cassert>
#include <thread>
#include <iostream>

Core::ExclusiveMonitor::~ExclusiveMonitor()=default;

int main() {
    Core::Memory::Memory memory;
    Core::StandaloneExclusiveMonitor m(memory,2);
    assert(!m.ExclusiveWrite64(0,0,123));
    assert(m.ExclusiveRead64(0,0)==0);
    assert(m.ExclusiveWrite64(0,0,9));
    assert(memory.Read64(0)==9);
    assert(!m.ExclusiveWrite64(0,0,7));
    m.ExclusiveRead64(0,0);m.ClearExclusive(0);
    assert(!m.ExclusiveWrite64(0,0,7));
    m.ExclusiveRead64(0,0);
    assert(!m.ExclusiveWrite64(0,8,7));
    assert(!m.ExclusiveWrite64(0,0,7));
    m.ExclusiveRead8(0,0);
    assert(!m.ExclusiveWrite64(0,0,7));
    assert(!m.ExclusiveWrite8(0,0,7));
    m.ExclusiveRead64(0,0);
    assert(memory.WriteExclusive64(0,13,9));
    assert(!m.ExclusiveWrite64(0,0,7));
    assert(memory.Read64(0)==13);
    // External CPU writers, including same-value writes and ABA, participate.
    m.ExclusiveRead64(0,0);
    memory.Write64(0,13);
    assert(!m.ExclusiveWrite64(0,0,7));
    m.ExclusiveRead64(0,0);
    memory.Write64(256,21);memory.Write64(256,13);
    assert(!m.ExclusiveWrite64(0,0,7));
    m.ExclusiveRead64(0,0);
    assert(memory.WriteExclusive64(0,13,13));
    assert(!m.ExclusiveWrite64(0,0,7));
    m.ExclusiveRead64(0,0);
    assert(!memory.WriteExclusive64(0,9,99));
    assert(m.ExclusiveWrite64(0,0,13));
    m.ExclusiveRead64(0,0);
    assert(m.StoreOrdinary(0,8,13));
    assert(!m.ExclusiveWrite64(0,0,7));
    m.ExclusiveRead64(0,0);
    assert(m.StoreOrdinary(256,8,13));
    assert(!m.ExclusiveWrite64(0,0,7));
    m.ExclusiveRead64(0,0);m.ExclusiveRead64(1,256);
    assert(m.ExclusiveWrite64(1,256,13));
    assert(!m.ExclusiveWrite64(0,0,7));
    m.ExclusiveRead64(0,0);
    assert(m.StoreOrdinary(64,8,0));
    assert(m.ExclusiveWrite64(0,0,13));
    m.ExclusiveRead64(0,0);m.ExclusiveRead64(1,8);
    assert(m.ExclusiveWrite64(0,0,14));
    assert(!m.ExclusiveWrite64(1,8,7));
    m.ExclusiveRead64(0,0);m.ExclusiveRead64(1,64);
    assert(m.ExclusiveWrite64(0,0,15));
    assert(m.ExclusiveWrite64(1,64,7));
    assert(m.ExclusiveRead128(0,128)==u128({0,0}));
    assert(m.ExclusiveWrite128(0,128,u128({9,10})));
    assert(memory.Read64(128)==9&&memory.Read64(136)==10);
    std::barrier sync(2);std::atomic<unsigned> wins{0};
    auto contend=[&](unsigned core) {
        for(unsigned i=0;i<1000;++i){
            auto x=m.ExclusiveRead64(core,192);
            sync.arrive_and_wait();
            if(m.ExclusiveWrite64(core,192,x+1))++wins;
            sync.arrive_and_wait();
        }
    };
    std::thread a(contend,0),b(contend,1);a.join();b.join();
    assert(wins==1000&&memory.Read64(192)==1000);
    std::cout<<"PASS pinned monitor: status, size/address mismatch, CLREX, CAS, granules and 1000 two-core races\\n";
}
'''

def main():
    fork=Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix='pinned-monitor-') as tmp:
        root=Path(tmp)
        for f in ('standalone_exclusive_monitor.cpp','standalone_exclusive_monitor.h','exclusive_monitor.h'):
            path=Path('core/arm')/f
            (root/path).parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(fork/'src'/path,root/path)
        (root/'kart_runtime').mkdir()
        shutil.copyfile(fork/'src/kart_runtime/reservation_journal.h',root/'kart_runtime/reservation_journal.h')
        (root/'common').mkdir()
        (root/'common/common_types.h').write_text(TYPES)
        (root/'core/memory.h').write_text(MEMORY)
        (root/'test.cpp').write_text(TEST)
        subprocess.run([os.environ.get('CXX','c++'),'-std=c++20','-O2','-Wall','-Wextra','-Werror','-pthread',
                        '-I',str(root),str(root/'core/arm/standalone_exclusive_monitor.cpp'),
                        str(root/'test.cpp'),'-o',str(root/'test')],check=True)
        subprocess.run([str(root/'test')],check=True,timeout=30)
        subprocess.run([os.environ.get('CXX','c++'),'-std=c++20','-O2','-Wall','-Wextra','-Werror','-pthread','-I',str(root/'kart_runtime'),str(fork/'src/kart_runtime/tests/test_reservation_journal.cpp'),'-o',str(root/'journal-test')],check=True)
        subprocess.run([str(root/'journal-test')],check=True,timeout=30)
        for name in ("query_report", "split_scalar", "reservation_lease", "device_scalar_journal", "kernel_copy_journal"):
            source = fork / "src/kart_runtime/tests" / f"test_{name}.cpp"
            binary = root / name
            subprocess.run([os.environ.get("CXX", "c++"), "-std=c++20", "-O2", "-Wall",
                            "-Wextra", "-Werror", "-pthread", str(source), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True, timeout=30)

if __name__=='__main__':
    main()
