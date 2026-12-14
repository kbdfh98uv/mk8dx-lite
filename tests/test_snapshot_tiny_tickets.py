#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the patched snapshot pool with real threads and synthetic GPU reads."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

source = Path(sys.argv[1]).read_text()
pool = source[source.index("class SnapshotCopyPool {"):source.index("\nclass SnapshotBuffer {")]
# Expose scheduler counters to the harness, without altering scheduling code.
pool = pool.replace("private:", "public:")
harness = r'''
#include <algorithm>
#include <atomic>
#include <cassert>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <span>
#include <system_error>
#include <thread>
#include <vector>
using u8 = std::uint8_t;
using u64 = std::uint64_t;
static std::vector<u8> src(2 << 20);
namespace KrPlatform { void SetCurrentThreadName(const char*) {} }
namespace Core::NvnHost {
bool ReadGpuMemory(u64 gpu, u8* dst, u64 bytes) {
    if (gpu >= src.size()) return false;
    assert(bytes <= src.size() - gpu);
    std::memcpy(dst, src.data() + gpu, bytes);
    return true;
}
bool ReadGpuMemoryInSubmit(u64 gpu, u8* dst, u64 bytes) {
    return ReadGpuMemory(gpu, dst, bytes);
}
}
''' + pool + r'''
int main(int argc, char**) {
    for (size_t i = 0; i < src.size(); ++i) src[i] = static_cast<u8>((i ^ (i >> 8)) * 29);
    const bool bench = argc > 1;
    for (bool zero_fill : {false, true}) {
        SnapshotCopyPool pool(zero_fill);
        for (unsigned shape = 0; shape < 8; ++shape) {
            std::vector<SnapshotCopyPool::Job> jobs;
            const size_t count = shape == 0 ? 3 : shape == 1 ? 127 : shape == 2 ? 128 :
                                 shape == 3 ? 129 : shape == 4 ? 257 : 513;
            std::vector<u8> expected(17, 0xa5);
            size_t failures = 0;
            u64 total = 0;
            for (size_t j = 0; j < count; ++j) {
                const u64 bytes = shape == 7 && j == 3 ? 600000 :
                                  shape == 6 && j == 13 ? 4097 :
                                  shape == 5 ? 64 :
                                  shape == 3 ? 2048 : 4096;
                const size_t at = expected.size();
                const u64 addr = !bench && shape != 7 && j % 31 == 7 ? 1ull << 36 : (j * 10637) % 900000;
                jobs.push_back({addr, at, bytes});
                total += bytes;
                expected.resize(at + bytes + 9, 0xa5);
                if (addr < src.size()) std::memcpy(expected.data() + at, src.data() + addr, bytes);
                else if (zero_fill) {
                    std::memset(expected.data() + at, 0, bytes);
                    ++failures;
                }
            }
            std::vector<u8> out(expected.size(), 0xa5);
            const bool parallel = !pool.workers.empty() && count >= 4 && total >= (256u << 10);
            const bool grouped = parallel && shape >= 2 && shape <= 4;
            const auto start = std::chrono::steady_clock::now();
            const unsigned rounds = bench ? 800 : 31;
            for (unsigned r = 0; r < rounds; ++r) {
                if (!bench) std::fill(out.begin(), out.end(), 0xa5);
                pool.Run(jobs, out.data(), total);
                if (!bench) assert(out == expected);
                assert(pool.TakeFailures() == failures);
#ifndef SNAP_BASELINE
                if (parallel && shape != 7) {
                    const size_t width = grouped ? 4 : 1;
                    const size_t claims = (count + width - 1) / width;
                    assert(pool.ticket_width == width);
                    assert(pool.next.load() == width * (claims + pool.workers.size() + 1));
                }
#else
                (void)grouped;
#endif
            }
            assert(out == expected);
            if (bench && !zero_fill)
                std::printf("%u %.1f\n", shape, std::chrono::duration<double, std::micro>(
                    std::chrono::steady_clock::now() - start).count() / rounds);
        }
    }
}
'''
bench = "--bench" in sys.argv
baseline = "--baseline" in sys.argv
with tempfile.TemporaryDirectory() as tmp:
    cpp = Path(tmp) / "check.cpp"
    exe = Path(tmp) / "check"
    cpp.write_text(harness)
    flags = ["-O3"] if bench else ["-O1", "-g", "-fsanitize=address,undefined", "-no-pie"]
    if baseline:
        flags += ["-DSNAP_BASELINE"]
    subprocess.run([os.getenv("CXX", "c++"), "-std=c++20", "-Wall", "-Wextra", "-Werror",
                    "-pthread", *flags, str(cpp), "-o", str(exe)], check=True, timeout=120)
    for workers in (("2",) if bench else ("0", "1", "2", "3")):
        subprocess.run([str(exe)] + (["bench"] if bench else []),
                       env=dict(os.environ, KARTRECOMP_SNAP_THREADS=workers), check=True, timeout=120)
    if not bench:
        print("Snapshot copy pool: 1,984 batches matched (0–3 helpers, ASan/UBSan)")

