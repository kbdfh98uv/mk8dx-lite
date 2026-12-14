#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the Windows renderer's exact QPC conversion with stubbed clock calls."""

import argparse
import os
from pathlib import Path
import shlex
import subprocess
import tempfile

FIXTURE = r"""
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <limits>
using u64 = std::uint64_t;
using s64 = std::int64_t;

struct LARGE_INTEGER { s64 QuadPart; };
s64 rate;
s64 stamp;
bool rate_ok = true, counter_ok = true;
unsigned frequency_reads = 0, counter_reads = 0;
bool QueryPerformanceFrequency(LARGE_INTEGER* value) {
    value->QuadPart = rate;
    ++frequency_reads;
    return rate_ok;
}
bool QueryPerformanceCounter(LARGE_INTEGER* value) {
    value->QuadPart = stamp;
    ++counter_reads;
    return counter_ok;
}
@CLOCK@
int main(int argc, char** argv) {
    assert(argc == 2);
    rate = std::strtoll(argv[1], nullptr, 10);
    if (rate <= 0) {
        rate_ok = rate != -1;
        assert(WindowsPresentClockNs() == 0 && counter_reads == 0 && frequency_reads == 1);
        return 0;
    }
    const __uint128_t max = std::numeric_limits<u64>::max();
    unsigned checked = 0;
    for (u64 i=0; i < 4096; ++i) {
        for (const u64 start : {u64{0}, u64{1} << 34, u64{1} << 46, u64{1} << 62}) {
            stamp = static_cast<s64>(start + i*1017);
            const __uint128_t expected = static_cast<__uint128_t>(stamp) * 1'000'000'000 / rate;
            const bool unsafe_remainder = static_cast<u64>(stamp) % static_cast<u64>(rate) > max / 1'000'000'000;
            assert(WindowsPresentClockNs() == (expected <= max && !unsafe_remainder ? static_cast<u64>(expected) : 0));
            ++checked;
        }
    }
    stamp = -1;
    assert(WindowsPresentClockNs() == 0);
    stamp = 1000;
    counter_ok = false;
    assert(WindowsPresentClockNs() == 0);
    assert(frequency_reads == 1);
    std::cout << rate << ": " << checked << " QPC conversions\n";
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("renderer", type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    text = args.renderer.read_text()
    first = text.index("u64 WindowsPresentClockNs()")
    last = text.index("\n#endif", first)
    fixture = FIXTURE.replace("@CLOCK@", text[first:last])
    with tempfile.TemporaryDirectory() as tmpdir:
        src, exe = Path(tmpdir) / "fixture.cpp", Path(tmpdir) / "fixture"
        src.write_text(fixture)
        flags = ["-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror"]
        if args.sanitize:
            flags += ["-fsanitize=address,undefined", "-fno-pie", "-no-pie"]
        subprocess.run([*shlex.split(os.environ.get("CXX", "c++")), *flags, str(src), "-o", str(exe)],
                       check=True)
        for rate in (0, -1, 1, 3_579_545, 10_000_000, 3_400_000_003, 1 << 53):
            subprocess.run([str(exe), str(rate)], check=True)


if __name__ == "__main__":
    main()
