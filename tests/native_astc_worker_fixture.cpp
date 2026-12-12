// SPDX-License-Identifier: GPL-3.0-or-later
// Link once with the pinned ASTC decoder and once with the patched decoder
// (rename the former entry point via -DDecompress=DecompressReference).
#include <algorithm>
#include <array>
#include <cassert>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <future>
#include <span>
#include <vector>
#include "common/thread_worker.h"
#include "video_core/textures/astc.h"

namespace Common {
void SetCurrentThreadName(const char*) {}
}
namespace Tegra::Texture {
Common::ThreadWorker& GetThreadWorkers() {
    const char* env = std::getenv("ASTC_FIXTURE_WORKERS");
    static Common::ThreadWorker workers(env ? std::max(1, std::atoi(env)) : 2, "ASTC-fixture");
    return workers;
}
namespace ASTC {
void DecompressReference(std::span<const uint8_t>, uint32_t, uint32_t, uint32_t, uint32_t,
                         uint32_t, std::span<uint8_t>);
}
}
using namespace Tegra::Texture::ASTC;

struct Case {
    unsigned w, h, d, bw, bh, cols, rows;
    std::vector<uint8_t> blocks, pixels;
    Case(unsigned w_, unsigned h_, unsigned d_, unsigned bw_, unsigned bh_) :
        w(w_), h(h_), d(d_), bw(bw_), bh(bh_), cols((w + bw - 1) / bw),
        rows((h + bh - 1) / bh), blocks(static_cast<size_t>(d) * cols * rows * 16),
        pixels(static_cast<size_t>(w) * h * d * 4) {
        for (size_t i = 0; i < blocks.size(); i += 16) {
            blocks[i] = 0xfc; blocks[i + 1] = 0xfd; // LDR void-extent
            for (size_t channel = 0; channel < 4; ++channel)
                blocks[i + 9 + 2 * channel] = static_cast<uint8_t>((i / 16) + channel * 51);
        }
        for (size_t z = 0; z < d; ++z)
            for (size_t y = 0; y < h; ++y)
                for (size_t x = 0; x < w; ++x) {
                    const size_t i = ((z * rows + y / bh) * cols + x / bw) * 16;
                    const size_t px = ((z * h + y) * w + x) * 4;
                    for (size_t c = 0; c < 4; ++c) pixels[px + c] = blocks[i + 9 + 2 * c];
                }
    }

    void Check() const {
        std::vector<uint8_t> base(pixels.size() + 64, 0xa5), copy = base;
        DecompressReference(blocks, w, h, d, bw, bh, std::span(base).first(pixels.size()));
        Decompress(blocks, w, h, d, bw, bh, std::span(copy).first(pixels.size()));
        assert(base == copy);
        assert(std::equal(pixels.begin(), pixels.end(), copy.begin()));
        assert(std::all_of(copy.begin() + pixels.size(), copy.end(), [](auto b) { return b == 0xa5; }));
    }

    void Bench() const {
        auto old = pixels, next = pixels;
        DecompressReference(blocks, w, h, d, bw, bh, old);
        Decompress(blocks, w, h, d, bw, bh, next);
        const auto measure = [&](auto decode, auto& out) {
            const unsigned repeat = std::clamp<unsigned>(8000000u / (w * h * d), 14, 160);
            const auto start = std::chrono::steady_clock::now();
            for (unsigned n = 0; n < repeat; ++n) decode(blocks, w, h, d, bw, bh, out);
            const auto elapsed = std::chrono::steady_clock::now() - start;
            return std::chrono::duration<double, std::micro>(elapsed).count() / repeat;
        };
        for (int trial = 0; trial < 7; ++trial) {
            double before, after;
            if (trial % 2) { after = measure(Decompress, next); before = measure(DecompressReference, old); }
            else { before = measure(DecompressReference, old); after = measure(Decompress, next); }
            assert(old == pixels && next == pixels);
            std::printf("%ux%ux%u %ux%u: %.1f %.1f\n", w, h, d, bw, bh, before, after);
        }
    }
};

int main(int argc, char**) {
    if (argc > 1) {
        for (const auto& c : {Case(65, 57, 1, 4, 4), Case(65, 63, 1, 4, 4),
                              Case(187, 381, 1, 6, 6), Case(191, 385, 1, 6, 6),
                              Case(512, 512, 1, 4, 4), Case(1024, 1024, 1, 4, 4),
                              Case(65, 257, 5, 4, 4)})
            c.Bench();
        return 0;
    }
    unsigned cases = 0;
    for (const auto bw : {4, 6, 12})
        for (const auto bh : {4, 6, 12})
            for (const auto rows : {1, 2, 15, 16, 17, 63, 64, 65})
                for (const auto d : {1, 3}) {
                    Case(bw * 3 - 1, bh * rows - 1, d, bw, bh).Check();
                    ++cases;
                }
    const Case a(127, 259, 2, 4, 4), b(257, 513, 3, 6, 5);
    auto concurrent = std::async(std::launch::async, [&] { for (int i = 0; i < 16; ++i) a.Check(); });
    for (int i = 0; i < 16; ++i) b.Check();
    concurrent.get();
    std::printf("%u ASTC layouts plus 32 concurrent checks: exact RGBA and guards\n", cases);
}
