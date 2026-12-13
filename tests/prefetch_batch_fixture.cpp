// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <array>
#include <atomic>
#include <cassert>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <memory>
#include <optional>
#include <utility>
#include <thread>
#include <set>
#include <span>
#include <vector>
#include "src/suyu_cmd/native_gpu/low_spec_parallel.h"
using u32=std::uint32_t; using u64=std::uint64_t;
namespace LowSpec=KartRecomp::LowSpec;
namespace Tegra::Texture { struct TICEntry { u64 id; int format=1; u64 guest=257; u32 pitch=0,height=16; }; }
namespace VideoCore::Surface {
u64 DefaultBlockHeight(int f) { return f==2 ? 6 : 1; }
u64 DefaultBlockWidth(int f) { return f==2 ? 6 : 1; }
bool IsPixelFormatASTC(int f) { return f==2; }
}
namespace VideoCommon {
enum class ImageType { Linear, e2D, e1D, Buffer };
struct ImageInfo {
    static inline unsigned estimates = 0;
    int format;
    ImageType type;
    u64 guest;
    u32 pitch;
    struct { u32 height; } size;
    u32 num_samples{1};
    explicit ImageInfo(const Tegra::Texture::TICEntry& t)
        : format(t.format), type(t.pitch ? ImageType::Linear : ImageType::e2D),
          guest(t.guest), pitch(t.pitch), size{t.height} { ++estimates; }
};
u64 CalculateGuestSizeInBytes(const ImageInfo& info) { return info.guest; } }
namespace fmt {template<class... A> void print(A&&...) {}}
template<class... A> void Log(A&&...) {}
#define LOG_INFO(category, ...) Log(__VA_ARGS__)
constexpr int VK_FORMAT_UNDEFINED=0;
int MapPixelFormat(int f) { return f ? f : VK_FORMAT_UNDEFINED; }
struct DecodedTexture {
    static inline std::atomic<unsigned> defaults{0};
    DecodedTexture() { ++defaults; }
    explicit DecodedTexture(size_t size, unsigned char value) : output(size, value) {}
    DecodedTexture(DecodedTexture&& other) noexcept
        : output(std::move(other.output)), live(std::exchange(other.live, nullptr)), active(other.active),
          status(other.status), info(other.info) {}
    ~DecodedTexture() {
        if (live) {
            live->fetch_sub(output.size());
            active->store(false);
        }
    }
    std::vector<unsigned char> output;
    std::atomic<u64>* live = nullptr;
    std::atomic<bool>* active = nullptr;
    int status=0;
    struct { int format=1; struct {unsigned width=16,height=16;} size; struct {int levels=1;} resources; } info;
};
struct SampledTexture {bool ok=true; int format=1;};
/* EXACT_PREFETCH_LIST */
struct Backend {
    std::vector<u64> deferred_keys;
    std::vector<std::thread> pre_threads; // non-joinable placeholders for opted-in cache tests
    size_t cache_probes = 0;
    std::map<u64,SampledTexture> sampled;
    std::vector<u64> order;
    std::array<std::atomic<unsigned>,256> decoded{};
    std::array<std::atomic<bool>,256> payload_active{};
    unsigned frames=0,textures_deferred_frames=0;
    int scenario=0;
    bool stress=false;
    u64 low_spec_texture_batch_splits=0, low_spec_texture_batch_oversized=0;
    std::atomic<u64> live_bytes{0}, high_water{0};
    void Count(DecodedTexture& d, u64 id) {
        d.live = &live_bytes;
        d.active = &payload_active[id];
        assert(!d.active->exchange(true));
        const u64 live=live_bytes.fetch_add(d.output.size())+d.output.size();
        u64 peak=high_water.load();
        while (peak<live && !high_water.compare_exchange_weak(peak,live)) {}
    }
    static u32 BoundedMemorySetting(const char* value,u32 fallback,u32 limit) {
        if(!value)return fallback;
        auto n=std::strtoul(value,nullptr,10); return n&&n<=limit?static_cast<u32>(n):fallback;
    }
    size_t PayloadBytes(const Tegra::Texture::TICEntry& t) const { return stress ? t.guest : 257; }
    bool Hit(u64 id) const {return scenario==1 || (scenario==2 && id%3==0);}
    bool TakePredecoded(u64 key,const Tegra::Texture::TICEntry& tic,std::optional<DecodedTexture>& out) {
        ++cache_probes;
        assert(key==tic.id && !out);
        if (!Hit(key)) return false;
        DecodedTexture from_cache(PayloadBytes(tic), static_cast<unsigned char>(key));
        Count(from_cache, tic.id);
        out.emplace(std::move(from_cache));
        return true;
    }
    DecodedTexture DecodeTexture(const Tegra::Texture::TICEntry& tic) {
        assert(!Hit(tic.id)); ++decoded[tic.id];
        DecodedTexture d; d.output.assign(PayloadBytes(tic),static_cast<unsigned char>(tic.id)); Count(d, tic.id); return d;
    }
    SampledTexture CreateTexture(const Tegra::Texture::TICEntry& tic,DecodedTexture& d) {
        assert(d.output.size()==PayloadBytes(tic));
        for(auto v:d.output)assert(v==static_cast<unsigned char>(tic.id));
        // Even mock failures keep the CPU copy until the caller destroys it.
        // The next upload must observe the previous payload already released.
        assert(payload_active[tic.id]);
        if (!order.empty() && order.back() != tic.id) assert(!payload_active[order.back()]);
        order.push_back(tic.id);return {tic.id%5!=0,tic.id%5==0?VK_FORMAT_UNDEFINED:1};
    }
/* PATCHED_PREFETCH */
};
int main(){
    constexpr u64 mib=1u<<20;
    const auto expected_mib = Backend::BoundedMemorySetting(
        std::getenv("KARTRECOMP_NATIVE_TEX_BATCH_MIB"), 0, 512);
    assert(Backend::TextureBatchMiB() == expected_mib);
    assert(Backend::EstimatePrefetchBytes({1,2,1*mib})==12*mib+4096);
    assert(Backend::EstimatePrefetchBytes({1,1,1*mib})==3*mib+4096);
    assert(Backend::EstimatePrefetchBytes({1,1,99,4096,256})==3*mib+4096);
    assert(Backend::EstimatePrefetchBytes({1,1,65*mib})==4096);
    assert(Backend::EstimatePrefetchBytes({1,0,8*mib})==4096);
    for (const size_t count : {0u, 1u, 13u, 97u, 600u, 1100u}) {
        Backend b;
        std::vector<PrefetchTextureJob> jobs;
        std::set<u64> expected;
        const auto done = count / 3;
        for (size_t i = 0; i < count; ++i) {
            const u64 key = (17 * i) % 521;
            jobs.push_back({key, {key}});
            if (i >= done) expected.insert(key);
        }
        b.SetDeferredTextureKeys(jobs, done);
        for (u64 key = 0; key < 600; ++key)
            assert(b.IsDeferredTexture(key) == expected.contains(key));
        const auto capacity = b.deferred_keys.capacity();
        b.PrefetchTextures({});
        assert(b.deferred_keys.empty() && !b.IsDeferredTexture(17));
        assert(b.deferred_keys.capacity() == capacity);
        if (count == 1100) {
            b.SetDeferredTextureKeys(jobs, 0);
            assert(b.deferred_keys.capacity() > 1024);
            b.PrefetchTextures({});
            assert(b.deferred_keys.capacity() == 0);
        }
    }
    for (unsigned sample = 0; sample < 128; ++sample) {
        const size_t chunk = Backend::BoundedMemorySetting(
            std::getenv("KARTRECOMP_NATIVE_TEX_BATCH"), 16, 16);
        const u64 cap = expected_mib * mib;
        Backend b;
        std::vector<PrefetchTextureJob> jobs;
        for (u64 i = 1; i <= 49; ++i) {
            const int format = (sample + i) % 7 == 0 ? 2 : 1;
            const u64 guest = (((sample + 1) * (i + 7)) % 59) * (mib / 4);
            jobs.push_back({i, {i, format, guest}});
        }
        u64 splits = 0, oversized = 0;
        if (cap) {
            for (size_t done = 0; done < jobs.size();) {
                const size_t max_end = std::min(jobs.size(), done + chunk);
                size_t end = done;
                u64 used = 0;
                while (end < max_end) {
                    const u64 cost = Backend::EstimatePrefetchBytes(jobs[end].second);
                    if (end != done && (used > cap || cost > cap - used)) break;
                    used += cost;
                    ++end;
                }
                splits += end < max_end;
                oversized += used > cap;
                done = end;
            }
        }
        VideoCommon::ImageInfo::estimates = 0;
        b.PrefetchTextures(jobs);
        assert(b.order.size() == jobs.size());
        for (size_t i = 0; i < jobs.size(); ++i) assert(b.order[i] == jobs[i].first);
        assert(b.low_spec_texture_batch_splits == splits);
        assert(b.low_spec_texture_batch_oversized == oversized);
        assert(VideoCommon::ImageInfo::estimates == (cap ? jobs.size() : 0));
    }
    if (std::getenv("KARTRECOMP_TEST_BATCH_RSS")) {
        Backend b;b.stress=true;b.scenario=2;b.pre_threads.emplace_back();
        std::vector<PrefetchTextureJob> jobs;
        for (u64 i=1;i<=12;++i) jobs.push_back({i,{i,1,16*mib}});
        b.PrefetchTextures(jobs);
        assert(b.order.size()==12&&b.live_bytes==0);
        for (u64 i=1;i<=12;++i) assert(b.order[i-1]==i);
        const auto* limit=std::getenv("KARTRECOMP_NATIVE_TEX_BATCH_MIB");
        const u64 batch=Backend::BoundedMemorySetting(std::getenv("KARTRECOMP_NATIVE_TEX_BATCH"),16,16);
        const u64 expected=(limit && std::strtoul(limit,nullptr,10)) ? 16*mib : std::min(batch,u64{12})*16*mib;
        assert(b.high_water==expected);
        assert(b.low_spec_texture_batch_splits==(expected_mib?11u:0u));
        assert(b.low_spec_texture_batch_oversized==(expected_mib?12u:0u));
        // Two calls accumulate the counters. 3 MiB guest payloads estimate just over
        // 9 MiB per texture: a 32 MiB cap allows three instead of four.
        Backend bounded;
        for (auto& job : jobs) job.second.guest=3*mib;
        bounded.PrefetchTextures(jobs);
        bounded.order.clear();
        bounded.PrefetchTextures(jobs);
        assert(bounded.low_spec_texture_batch_splits==(expected_mib?6u:0u));
        assert(bounded.low_spec_texture_batch_oversized==0);
        std::printf("Mock decoded payload peak: %llu MiB\n", static_cast<unsigned long long>(b.high_water/mib));
        return 0;
    }
    for(int mode=0;mode<3;++mode)for(unsigned n=2;n<=129;++n){
        Backend b;b.scenario=mode;
        if (mode) b.pre_threads.emplace_back();
        std::vector<PrefetchTextureJob> jobs;
        for(u64 i=1;i<=n;++i)jobs.push_back({i,{i}});
        const unsigned defaults_before = DecodedTexture::defaults.load();
        b.PrefetchTextures(jobs);
        const unsigned misses = mode == 1 ? 0u : mode == 2 ? n - n / 3 : n;
        assert(DecodedTexture::defaults.load() - defaults_before == misses);
        assert(b.live_bytes == 0);
        assert(b.order.size()==n&&b.sampled.size()==n&&b.deferred_keys.empty());
        assert(b.cache_probes == (mode ? n : 0));
        for(u64 i=1;i<=n;++i){assert(b.order[i-1]==i);assert(b.decoded[i]==(b.Hit(i)?0u:1u));}
    }
}
