#!/usr/bin/env python3
"""Test the real snapshot partition helper against an independent splitter."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("renderer", type=Path)
    parser.add_argument("--benchmark", action="store_true")
    args = parser.parse_args()
    src = args.renderer.read_text()
    method = re.search(r"    static std::span<const Job> PrepareJobs\(.*?\n    \}", src, re.S)[0]
    scan = re.search(r"        const auto first_other = jobs.size\(\) < 128.*?const bool already_partitioned =.*?\n        \}\);",
                     src, re.S)[0]
    preamble = """
#include <algorithm>
#include <cassert>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <span>
#include <vector>
using u64 = uint64_t;
struct Job { u64 gpu; size_t at; u64 bytes; bool operator==(const Job&) const = default; };
"""
    body = r"""
[[gnu::noinline]] std::span<const Job> call(const std::vector<Job>& jobs, std::vector<Job>& split, u64 piece) {
@SCAN@
    return PrepareJobs(jobs, split, piece, already_partitioned,
                       static_cast<size_t>(first_other - jobs.begin()));
}

[[gnu::noinline]] std::span<const Job> reference(const std::vector<Job>& jobs, std::vector<Job>& out, u64 piece) {
    out.clear();
    for (auto j : jobs)
        while (j.bytes) {
            const auto n = std::min(piece, j.bytes);
            out.push_back({j.gpu, j.at, n});
            j = {j.gpu + n, j.at + n, j.bytes - n};
        }
    return out;
}

int main(int argc, char**) {
    std::vector<Job> jobs, split, expected;
    unsigned cases = 0;
    for (auto count : {0, 1, 32, 127, 128, 129, 512, 2048})
        for (int prefix = 0; prefix <= count; ++prefix)
            for (u64 piece : {65536, 131072})
                for (u64 suffix : {u64{0}, u64{4096}, u64{4097}, piece, piece + 1, piece * 3}) {
                    jobs.clear();
                    for (int i = 0; i < count; ++i)
                        jobs.push_back({0x100000 + i * u64{0x100000}, i * size_t{0x100000},
                                        i < prefix ? 1 + ((i * 113) & u64{4095}) : suffix});
                    auto actual = call(jobs, split, piece);
                    auto want = reference(jobs, expected, piece);
                    assert(std::ranges::equal(actual, want));
                    const bool whole = std::ranges::all_of(jobs, [=](auto j) {
                        return j.bytes && j.bytes <= piece;
                    });
                    assert(actual.empty() || (actual.data() == jobs.data()) == whole);
                    ++cases;
                }
    std::printf("%u equivalent mixed/fast-path cases\n", cases);
    if (argc == 1) return 0;
    for (int prefix : {0, 128, 512, 2048}) {
        jobs.assign(prefix, {1024, 64, 4096});
        jobs.push_back({65536, 1024, 2 * 65536 + 7});
        const auto bench = [&](auto fn) {
            size_t sum = 0;
            const auto t = std::chrono::steady_clock::now();
            for (int i = 0; i < 30000; ++i) {
                jobs.back().gpu ^= 0x1000;
                const auto v = fn(jobs, split, 65536);
                sum += v.back().gpu + v.size();
            }
            std::printf(" %.1f ns(%zu)", std::chrono::duration<double, std::nano>(
                std::chrono::steady_clock::now() - t).count() / 30000., sum);
        };
        std::printf("%d tiny jobs; reference/candidate:", prefix);
        bench(reference);
        bench(call);
        std::puts("");
    }
}
"""
    with tempfile.TemporaryDirectory() as td:
        cpp = Path(td) / "test.cpp"
        exe = Path(td) / "test"
        cpp.write_text(preamble + method + body.replace("@SCAN@", scan))
        flags = ["-O3"] if args.benchmark else [
            "-O2", "-fsanitize=address,undefined", "-fno-pie", "-no-pie"]
        subprocess.run(["g++", "-std=c++20", "-Wall", "-Wextra", "-Werror", *flags,
                        str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe), *(["bench"] if args.benchmark else [])], check=True)


if __name__ == "__main__":
    main()
