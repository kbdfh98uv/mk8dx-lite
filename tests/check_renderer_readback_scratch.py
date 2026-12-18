#!/usr/bin/env python3
"""Test the actual overwrite scratch policy from a patched upstream renderer."""
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import os


def main():
    renderer = Path(sys.argv[1]).read_text()
    start = renderer.index("    template <size_t kTrimCapacity>\n    struct ReadbackScratch")
    end = renderer.index("\n    };", start) + len("\n    };")
    assert "tex_check_scratch.ForOverwrite(check_bytes)" in renderer
    assert "tex_check_scratch.FinishFrame()" in renderer
    assert "index_scratch.FinishFrame()" in renderer
    source = """#include <bit>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <memory>
#include <iostream>
using u8 = std::uint8_t;
using std::size_t;
""" + renderer[start:end] + r"""
template <size_t threshold>
void test(size_t peak) {
    ReadbackScratch<threshold> scratch;
    const auto read = [&](size_t n, u8 value) {
        auto* bytes = scratch.ForOverwrite(n);
        std::memset(bytes, value, n);
        for (size_t j = 0; j < n; ++j) assert(bytes[j] == value);
        return bytes;
    };
    auto* initial = read(peak, 181);
    const auto peak_capacity = std::bit_ceil(peak);
    assert(scratch.capacity == peak_capacity);
    scratch.FinishFrame();
    // Even intermittent large checks should not incur reallocation.
    for (unsigned i = 0; i < 240; ++i) {
        const auto n = (i % 32 == 31) ? 256 * 1024 + 1 : 42;
        assert(read(n, u8(i)) == initial);
        scratch.FinishFrame();
        assert(scratch.capacity == peak_capacity);
    }
    assert(read(256 * 1024 + 1, 33) == initial);
    scratch.FinishFrame();
    for (unsigned i = 0; i < 119; ++i) {
        if (i % 2 == 0) assert(read(64 * 1024, u8(i)) == initial);
        scratch.FinishFrame();
        assert(scratch.capacity == peak_capacity);
    }
    scratch.FinishFrame();
    assert(scratch.capacity == 0 && !scratch.data);
    auto* normal = read(64 * 1024, 42);
    for (unsigned i = 0; i < 240; ++i) {
        assert(read(64 * 1024, u8(i)) == normal);
        scratch.FinishFrame();
        assert(scratch.capacity == 64 * 1024);
    }
    assert(read(peak, 201) && scratch.capacity == peak_capacity);
}
int main() {
    test<1024 * 1024>(4 * 1024 * 1024);
    test<4 * 1024 * 1024>(4 * 1000 * 1000 * 4);
    std::cout << "Texture scratch: 4 MiB -> 0 after 120 quiet frames -> 64 KiB on next small check; index policy preserved\n";
}
"""
    with tempfile.TemporaryDirectory() as tmp:
        cpp, exe = Path(tmp) / "scratch.cpp", Path(tmp) / "scratch"
        cpp.write_text(source)
        flags = shlex.split(os.environ.get("CXXFLAGS", ""))
        subprocess.run(shlex.split(os.environ.get("CXX", "c++")) +
                       ["-std=c++20", "-O2", *flags, str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
