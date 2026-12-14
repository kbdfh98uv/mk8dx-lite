// SPDX-License-Identifier: GPL-3.0-or-later
#include "src/suyu_cmd/native_gpu/low_spec_readonly_upload.h"
#include <cassert>
#include <vector>
#include <random>
#include <iostream>
using namespace KartRecomp::LowSpec;
static void CheckSnapshotRanges() {
    SnapshotRanges actual;
    static_assert(sizeof(SnapshotRanges) <= 4352);
    std::unordered_map<uint64_t, std::array<uint64_t, 3>> expected;
    constexpr uint64_t mul = 0x9E3779B97F4A7C15ULL;
    constexpr uint64_t inv = 0xf1de83e19937733dULL;
    static_assert(mul * inv == 1);
    // Make three distinct keys that fold to home zero, and two equal keys
    // from different ranges. The equal-key pair is tested inline and spilled.
    const auto address_for = [=](uint64_t key, uint64_t len) {
        return (key ^ len) * inv;
    };
    std::mt19937 rng(271);
    size_t passed = 0;
    size_t offset = 0;
    const auto test = [&](uint64_t address, uint64_t len) {
        const auto key = address * mul ^ len;
        const auto it = expected.find(key);
        const bool hit = it != expected.end() && it->second[0] == address && it->second[1] == len;
        const auto want = hit ? it->second[2] : offset;
        int allocs = 0;
        const auto [at, fresh] = actual.FindOrInsert(address, len, [&] {
            ++allocs;
            const auto pos = offset;
            offset += (len + 15) & ~uint64_t{15};
            return pos;
        });
        assert(at == want && fresh == !hit && allocs == int(!hit));
        expected[key] = {address, len, want};
        ++passed;
    };
    for (unsigned submit = 0; submit < 520; ++submit) {
        actual.Clear();
        expected.clear();
        const uint64_t key = uint64_t{4} << 7;
        if (submit % 2) {
            for (uint64_t i : {1, 2, 3})
                test(address_for(i << 7, 16), 16);
        }
        for (uint64_t n : {16, 32, 32, 16, 16})
            test(address_for(key, n), n);
        if (submit % 5 == 0) {
            // More unique keys than the inline table can hold.
            for (unsigned pass = 0; pass < 3; ++pass)
                for (uint64_t i = 1; i <= 512; ++i)
                    test(0x1000000 + i * 4096, 16 * (1 + i % 64));
        } else {
            for (unsigned i = 0; i < submit % 49; ++i) {
                const uint64_t k = rng() % 47;
                test(0x1000000 + k * 256, 16 * (1 + k % 8));
            }
        }
    }
    std::cout << passed << " snapshot range/collision/reset comparisons PASS\n";
}

int main(){
 CheckSnapshotRanges();
 ReadOnlyUploads cache;
 std::mt19937 rng(821);
 size_t tested=0;
 for(unsigned t=0;t<100000;++t){
  const uint64_t key=rng(), n=1+rng()%4096, avail=rng()%(n+1), offset=(rng()%10000)*16;
  cache.Store(key,n,avail,offset);
  uint64_t len=1+rng()%8192, have=rng()%(len+1), align=1ull<<(rng()%10);
  if(t%2==0){len=1+rng()%n;have=std::min(avail,len);}
  const bool want=len<=n&&have==std::min(avail,len)&&offset%align==0;
  auto got=cache.Find(key,len,have,align); assert(bool(got)==want);if(got)assert(*got==offset);
  assert(!cache.Find(key^0x100, len,have,align));
  if(t%2)cache.Invalidate(key);else cache.Clear(); assert(!cache.Find(key,n,avail,16)); ++tested;
 }
 // The compact representation must never truncate a large request.
 static_assert(sizeof(ReadOnlyUploads)<=6152);
 constexpr uint64_t top=UINT32_MAX;
 cache.Store(0,top,top,top);assert(cache.Find(0,top,top,1)==top);
 cache.Store(0,top+1,top,0);assert(!cache.Find(0,1,1,1));
 cache.Store(0,16,16,top+1);assert(!cache.Find(0,1,1,1));
 cache.Store(0,16,17,0);assert(!cache.Find(0,1,1,1));
 cache.Store(0,16,16,0);assert(cache.Find(0,16,16,1)==0);
 // Untouched entries must stay invalid even when the generation cycles.
 ReadOnlyUploads rollover;
 for (unsigned slot=0;slot<256;++slot) rollover.Store(slot,64,48,16*slot);
 for (unsigned frame=1;frame<=768;++frame) {
  rollover.Clear();
  for (unsigned slot=0;slot<256;++slot) assert(!rollover.Find(slot,64,48,16));
  const uint64_t key=frame%256;
  rollover.Store(key,64,48,16*key);
  assert(rollover.Find(key,64,48,16)==16*key);
  assert(!rollover.Find(key^0x101,64,48,16)); // same folded slot, distinct key
  if(frame%3==0){
   rollover.Invalidate(key^0x101);
   assert(rollover.Find(key,64,48,16)==16*key);
   rollover.Invalidate(key);
   assert(!rollover.Find(key,64,48,16));
  }
 }
 LastIndexUpload index;
 for(unsigned width:{1,2,4})for(unsigned n:{1,7,32,4096,65536}){
  if(n*width>LastIndexUpload::Limit)continue;
  const size_t bytes=n*width;std::vector<uint8_t> data(bytes);for(auto &v:data)v=rng();
  index.Clear(); memcpy(index.Scratch(),data.data(),bytes);assert(!index.Find(7,bytes,width));
  index.Store(7,bytes,width,{256,42});
  for(unsigned t=0;t<100;++t){memcpy(index.Scratch(),data.data(),bytes);auto hit=index.Find(7,bytes,width);assert(hit&&hit->offset==256&&hit->highest==42);assert(!index.Find(8,bytes,width));assert(!index.Find(7,bytes,width^1));index.Scratch()[rng()%bytes]^=1;assert(!index.Find(7,bytes,width));++tested;}
  index.Clear();assert(!index.Find(7,bytes,width));
 }
 // Byte 255 is preserved; this path did not treat it as restart.
 for (unsigned n=0;n<=1024;++n) {
  for (unsigned offset : {0u, 1u, 4u, 15u}) {
   std::vector<uint8_t> src(n+offset,0xA5), dst(2*n+offset,0x5A);
   auto* in=src.data()+offset; auto* out=dst.data()+offset;
   uint32_t expected=0;
   for (unsigned i=0;i<n;++i) {
    in[i]=rng()%(1+n%256);
    expected=std::max<uint32_t>(expected,in[i]);
   }
   assert(WidenIndices8(in,out,n)==expected);
   for (unsigned i=0;i<n;++i) {
    uint16_t got;
    std::memcpy(&got,out+i*sizeof(got),sizeof(got));
    assert(got==in[i]);
   }
   for (unsigned i=0;i<offset;++i) assert(dst[i]==0x5A && src[i]==0xA5);
   ++tested;
  }
 }
 std::vector<uint8_t> big(65536,11), out(2*big.size());
 big.back()=255;
 assert(WidenIndices8(big.data(),out.data(),big.size())==255);
 uint16_t last;
 std::memcpy(&last,out.data()+out.size()-sizeof(last),sizeof(last));
 assert(last==255);
 // Check exact uploaded data, unaligned endpoints and unsigned bounds.
 // All-restart lists must return zero while still copying every restart word.
 for (unsigned n=0;n<=512;++n) {
  for (unsigned offset : {0u, 1u, 4u, 15u}) {
   std::vector<uint8_t> src(std::max(4*n+offset,1u),0xA5), dst(src.size(),0x5A);
   auto* in=src.data()+offset; auto* output=dst.data()+offset;
   uint32_t expected=0;
   for (unsigned i=0;i<n;++i) {
    const uint32_t word=(i%5==0 || n%5==0) ? UINT32_MAX :
                        (n%2 ? static_cast<uint32_t>(rng()) | 0x80000000u : rng() & 0xFFFF);
    std::memcpy(in+4*i,&word,sizeof(word));
    if(word!=UINT32_MAX)expected=std::max(expected,word);
   }
   assert(CopyIndices32(in,output,n)==expected);
   assert(std::memcmp(in,output,4*n)==0);
   for (unsigned i=0;i<offset;++i) assert(dst[i]==0x5A);
   ++tested;
  }
 }
 // Overwriting a full seed must equal the original seed/resize/copy path.
 // Partial writes preserve both the old bytes and zero-filled gaps.
 size_t uniform_cases=0;
 for (size_t seed_size : {0u,1u,16u,64u,256u,4096u}) {
  std::vector<uint8_t> seed(seed_size);
  for (auto& byte : seed) byte=rng();
  for (size_t existing : {0u,1u,17u,512u,4096u})
   for (size_t offset : {0u,1u,16u,63u,256u,8192u})
    for (size_t count : {0u,1u,16u,64u,256u,4096u,8192u}) {
     std::vector<uint8_t> bytes(count), actual(existing);
     for (auto& byte : bytes) byte=rng();
     for (auto& byte : actual) byte=rng();
     auto expected=actual;
     for (size_t repeat=0;repeat<2;++repeat) {
      if (expected.empty() && seed_size) expected=seed;
      if (expected.size()<offset+count) expected.resize(offset+count);
      if (count) std::memcpy(expected.data()+offset,bytes.data(),count);
      const auto* initial=actual.empty() && seed_size ? seed.data() : nullptr;
      UpdateUniformShadow(actual,initial,initial ? seed_size : 0,offset,bytes.data(),count);
      assert(actual==expected);
      for (auto& byte : bytes) byte=rng();
      ++uniform_cases;
     }
    }
 }
 std::cout<<uniform_cases<<" uniform seed/overwrite cases PASS\n";
 std::cout<<tested<<" equivalence/invalidation cases PASS\n";
}
