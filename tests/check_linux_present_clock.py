#!/usr/bin/env python3
"""Exercise the Linux present recorder with deterministic clock and Vulkan results.

Run with the patched vk_shadow_backend.cpp as the only argument.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    renderer = Path(sys.argv[1]).read_text()
    start = renderer.index("    std::ofstream low_spec_present_log;")
    end = renderer.index("\n    // Guest side", start)
    recorder = renderer[start:end]

    harness = r"""
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <fstream>
#include <string>
#include <time.h>
#include <unistd.h>
#include <vector>
using u64 = std::uint64_t;
enum VkResult { VK_SUCCESS, VK_ERROR };
struct Reading { u64 ns; bool ok; };
struct Row { u64 frame, stamp; double ms; };
static std::vector<Row> rows;  // Capture numeric values before formatting.
namespace fmt {
template<class... Tail>
std::string format(const char*, u64 frame, double ms, u64, u64, u64, u64 ns, u64 pid, Tail...) {
    assert(pid == static_cast<u64>(getpid()));
    rows.push_back({frame, ns, ms});
    return {};
}
}

struct Backend {
    static constexpr u64 ring_size = 1024, kFlights = 2, ring_head = 12, flight = 0;
    static constexpr u64 ring_overflows = 0, textures_deferred_frames = 0, skip_deferred = 0;
    u64 frames = 0, reads = 0;
    bool fg_on = false, fg_generated = false;
    Reading next{};
    static u64 TextureBatchMiB() { return 0; }
    int clock_gettime(clockid_t id, timespec* out) {
        assert(id == CLOCK_MONOTONIC);
        ++reads;
        if (!next.ok) return -1;
        out->tv_sec = next.ns / 1000000000;
        out->tv_nsec = next.ns % 1000000000;
        return 0;
    }
""" + recorder + r"""
    void step(u64 ns, bool ok = true, VkResult result = VK_SUCCESS) {
        ++frames;
        next = {ns, ok};
        RecordLowSpecPresent(result);
    }
};

int main(int argc, char** argv) {
    assert(argc == 3);
    Backend b;
    if (argv[2][0] == '0') {
        unsetenv("KARTRECOMP_LOW_SPEC_PRESENT_CSV");
        b.step(100);
        assert(!b.low_spec_present_opened && b.reads == 0 && rows.empty());
        return 0;
    }
    setenv("KARTRECOMP_LOW_SPEC_PRESENT_CSV", argv[1], 1);
    constexpr u64 ms = 1000000;
    b.step(990 * ms);
    b.step(1000 * ms + 1); // Check across a seconds boundary.
    b.step(0, false);
    b.step(1050 * ms);
    b.step(1090 * ms);
    b.step(1089 * ms); // Backward clock sample must break continuity.
    b.step(1100 * ms);
    b.step(1100 * ms); // Equal sample must also break continuity.
    b.step(1110 * ms);
    b.step(1140 * ms);
    b.step(1150 * ms, true, VK_ERROR);
    b.step(1160 * ms);
    b.step(1176 * ms);
    b.fg_generated = true;
    b.step(1180 * ms);
    b.fg_generated = false;
    b.step(1200 * ms);
    b.step(1240 * ms);
    b.fg_on = true;
    b.step(1248 * ms);
    b.fg_on = false;
    b.step(1250 * ms);
    b.step(1280 * ms);
    const Row expected[] = {
        {2, 1000 * ms + 1, 10.000001}, {5, 1090 * ms, 40},
        {10, 1140 * ms, 30}, {13, 1176 * ms, 16},
        {16, 1240 * ms, 40}, {19, 1280 * ms, 30},
    };
    assert(b.reads == 16);
    assert(rows.size() == sizeof(expected) / sizeof(Row));
    for (size_t i = 0; i < rows.size(); ++i)
        assert(rows[i].frame == expected[i].frame && rows[i].stamp == expected[i].stamp &&
               rows[i].ms == expected[i].ms);
}
"""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        cpp, exe = tmp / "clock.cpp", tmp / "clock"
        cpp.write_text(harness)
        subprocess.run([os.environ.get("CXX", "c++"), "-std=c++20", "-Wall", "-Wextra", "-Werror",
                        "-g", "-O1", "-fno-pie", "-no-pie", "-fsanitize=address,undefined",
                        str(cpp), "-o", str(exe)], check=True)
        for enabled in ("0", "1"):
            subprocess.run([str(exe), str(tmp / "present.csv"), enabled], check=True)
    print("PASS: one clock sample per eligible present; outages and rejected presents break continuity")


if __name__ == "__main__":
    main()
