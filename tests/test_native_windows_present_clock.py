#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the assembled Windows renderer's CSV writer with a deterministic QPC."""
import csv
from decimal import Decimal
import os
from pathlib import Path
import subprocess
import sys
import tempfile

PREAMBLE = r'''
#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <fstream>
#include <iomanip>
#include <sstream>
#include <string>
using u64 = std::uint64_t;
using VkResult = int;
constexpr VkResult VK_SUCCESS = 0;
u64 tick = 0;
u64 calls = 0;
u64 WindowsPresentClockNs() { ++calls; return tick; }
unsigned GetCurrentProcessId() { return 42; }
namespace fmt {
template<class... Args>
std::string format(const char*, u64 frame, double ms, Args... args) {
    std::ostringstream out;
    out << frame << ',' << std::fixed << std::setprecision(6) << ms;
    ((out << ',' << args), ...);
    return out.str() + '\n';
}
}
#undef __linux__
#ifndef _WIN32
#define _WIN32 1
#endif
struct Fixture {
    Fixture() = default;
    u64 frames = 0, ring_size = 1024, ring_head = 8, flight = 0, ring_overflows = 0;
    u64 textures_deferred_frames = 0, skip_deferred = 0;
    bool fg_on = false, fg_generated = false;
    static constexpr u64 kFlights = 2;
    static constexpr int TextureBatchMiB() { return 0; }
'''

DRIVER = r'''
};
int main() {
    Fixture fixture;
    // Epoch > 2^53: subtraction must happen before converting to double.
    constexpr u64 e = 9007199255000000ull;
    const u64 stamps[] = {e, e + 16777217, e + 67108864, 0, e + 88000000,
                          e + 104000000, e + 120000000, e + 136000000, e + 152000000,
                          e + 168000000, e + 184000000, e + 200000000, e + 195000000,
                          e + 211000000, e + 211000000, e + 227000000};
    for (u64 frame = 1; frame <= sizeof(stamps) / sizeof(stamps[0]); ++frame) {
        fixture.frames = frame;
        fixture.fg_generated = frame == 9;
        tick = stamps[frame - 1];
        fixture.RecordLowSpecPresent(frame == 7 ? -1 : VK_SUCCESS);
    }
    return calls == fixture.frames ? 0 : 1;
}
'''


def verify(renderer):
    text = renderer.read_text()
    start = text.index("    // Optional diagnostics: successful native queue-present intervals")
    end = text.index("    // Guest side", start)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source, binary, output = (root / x for x in ("fixture.cpp", "fixture", "present.csv"))
        source.write_text(PREAMBLE + text[start:end] + DRIVER)
        subprocess.run([os.getenv("CXX", "g++"), "-std=c++20", "-Wall", "-Wextra",
                        "-Werror", "-O2", str(source), "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True,
                       env={**os.environ, "KARTRECOMP_LOW_SPEC_PRESENT_CSV": str(output)})
        with output.open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        expected = [(2, 16777217), (3, 50331647), (6, 16000000), (11, 16000000),
                    (12, 16000000), (14, 16000000), (16, 16000000)]
        assert [(int(r["frame"]), int(Decimal(r["interval_ms"]) * 1_000_000))
                for r in rows] == expected, rows
        assert all(r["pid"] == "42" for r in rows)
        assert int(rows[1]["monotonic_ns"]) - int(rows[0]["monotonic_ns"]) == expected[1][1]
    print("One QPC read per call; seven exact intervals; failed/generated/missing/backwards/duplicate samples not bridged")


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
