"""Run against the patched vk_shadow_backend.cpp."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main(path):
    source = Path(path).read_text()
    start = source.index("    struct HotTextureCache {")
    end = source.index("\n    };", start) + len("\n    };")
    assert source.index("hot_sampled.Clear();") < source.index("sampled.erase(")
    code = r'''
#include <array>
#include <cassert>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <unordered_map>
#include <vector>
using u64 = std::uint64_t;
struct SampledTexture { u64 payload; };
''' + source[start:end] + r'''
int main() {
    std::unordered_map<u64, SampledTexture> map;
    HotTextureCache memo;
    assert(memo.Find(map, 0) == nullptr);
    auto* z = &map.emplace(0, SampledTexture{9}).first->second;
    memo.Remember(0,z);
    assert(memo.Find(map,0) == z);
    map.reserve(8192);
    assert(memo.Find(map,0) == z);
    *z = {17};
    assert(memo.Find(map,0)->payload == 17);
    memo.Clear();
    map.erase(0);
    assert(memo.Find(map,0) == nullptr);
    std::array<u64,8192> keys{};
    u64 rng=11;
    for (auto& k: keys) {
        rng ^= rng << 13; rng ^= rng >> 7; rng ^= rng << 17;
        k = rng;
        map.emplace(k, SampledTexture{k >> 19});
    }
    for (unsigned i=0;i<262144;++i) {
        const u64 k = i%13 == 0 ? i : keys[(i * 541u) % keys.size()];
        auto it = map.find(k);
        assert(memo.Find(map,k) == (it == map.end() ? nullptr : &it->second));
    }
#ifndef SANITIZED
    constexpr std::size_t n=1u<<20;
    for (unsigned width: {4u,32u,512u}) {
        std::vector<u64> sequence(n);
        for (std::size_t i=0;i<n;++i) sequence[i]=keys[i%width];
        for (int trial=0;trial<3;++trial) {
            const auto a=std::chrono::steady_clock::now();
            u64 expected=0, actual=0;
            for (u64 k: sequence) expected+=map.find(k)->second.payload;
            const auto b=std::chrono::steady_clock::now();
            for (u64 k: sequence) actual+=memo.Find(map,k)->payload;
            const auto c=std::chrono::steady_clock::now();
            assert(expected==actual);
            using ns=std::chrono::duration<double,std::nano>;
            std::printf("%u keys: %.2f -> %.2f ns/lookup\n",width,ns(b-a).count()/n,ns(c-b).count()/n);
        }
    }
#endif
}
'''
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "test.cpp", Path(tmp) / "test"
        src.write_text(code)
        for flags in (["-O3"], ["-O1", "-DSANITIZED", "-fsanitize=address,undefined", "-no-pie"]):
            subprocess.run([os.environ.get("CXX", "c++"), "-std=c++20",
                            *flags, str(src), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main(sys.argv[1])
