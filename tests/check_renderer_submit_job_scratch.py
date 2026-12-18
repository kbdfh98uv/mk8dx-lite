#!/usr/bin/env python3
"""Check renderer submit-job retention using the actual helper and job type."""

from pathlib import Path
import re
import subprocess
import sys
import tempfile


def main():
    renderer = Path(sys.argv[1]).read_text()
    scratch = re.search(r"template <typename Job>\nstruct SubmitJobScratch \{.*?\n\};",
                        renderer, re.S).group()
    job = re.search(r"class SnapshotCopyPool \{\npublic:\n(    struct Job \{.*?\n    \};)",
                    renderer, re.S).group(1)
    source = """
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <vector>
using u8 = uint8_t;
using u64 = uint64_t;
""" + job + "\n" + scratch + r"""
int main() {
    SubmitJobScratch<Job> scratch;
    const auto submit = [&](size_t count) {
        auto& jobs = scratch.jobs;
        jobs.clear();
        for (size_t i = 0; i < count; ++i)
            jobs.push_back({64 + i * 17, i * 32, 31});
        scratch.ObserveSubmit();
        for (size_t i = 0; i < count; ++i) {
            assert(jobs[i].gpu == 64 + i * 17);
            assert(jobs[i].at == i * 32);
            assert(jobs[i].bytes == 31);
        }
    };
    for (int i = 0; i < 125; ++i) {
        submit(16);
        scratch.EndFrame();
        assert(scratch.jobs.capacity() >= 16);
    }
    submit(32768);
    const auto peak = scratch.jobs.capacity();
    submit(16); // a late small submit must not hide an earlier burst
    scratch.EndFrame();
    for (int cycle = 0; cycle < 4; ++cycle) {
        for (int i = 0; i < 119; ++i) {
            if (i % 3 == 0) submit(48);
            scratch.EndFrame();
            assert(scratch.jobs.capacity() == peak);
        }
        submit(1025); // reset before the next quiet tick can trim
        submit(1);
        scratch.EndFrame();
        assert(scratch.jobs.capacity() == peak);
    }
    for (int i = 0; i < 119; ++i) {
        submit(16);
        scratch.EndFrame();
        assert(scratch.jobs.capacity() == peak);
    }
    scratch.EndFrame(); // no submit on this frame is also quiet
    assert(scratch.jobs.capacity() == 0);
    submit(16);
    std::printf("submit metadata: %zu -> 0 -> %zu bytes\n",
                peak * sizeof(Job), scratch.jobs.capacity() * sizeof(Job));
    submit(32768); // capacity regrows when needed, preserving all copies
    scratch.EndFrame();
    assert(scratch.jobs.size() == 32768);
}
"""
    with tempfile.TemporaryDirectory() as tmp:
        cpp = Path(tmp) / "scratch.cpp"
        cpp.write_text(source)
        exe = Path(tmp) / "scratch"
        subprocess.run(["g++", "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=address,undefined", "-fno-pie", "-no-pie",
                        str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
