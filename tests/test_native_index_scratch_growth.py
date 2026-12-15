"""Exercise the production index scratch type without a Vulkan device."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

SOURCE = r"""
#include <algorithm>
#include <bit>
#include <cassert>
#include <cstdint>
#include <cstring>
#include <iostream>
#include <memory>
#include <vector>
using u8 = std::uint8_t;
SCRATCH_DEFINITION

int main() {
    // Successful full reads, successful reads with unmapped tails, and a
    // failed initial read (the caller clears the whole prefix in this case).
    std::size_t cases = 0;
    for (std::size_t width : {1, 2, 4}) {
        IndexScratch scratch;
        for (auto count : {1, 2, 3, 7, 15, 16, 17, 31, 32, 33,
                           3000, 70, 8192, 8193, 131071, 9000, 4000000, 7}) {
            const auto bytes = count * width;
            const auto old_capacity = scratch.capacity;
            const auto* old_data = scratch.data.get();
            auto* output = scratch.ForOverwrite(bytes);
            assert(output && scratch.capacity >= bytes);
            assert(scratch.capacity <= 16 * 1024 * 1024);
            if (old_capacity >= bytes) {
                assert(output == old_data && scratch.capacity == old_capacity);
            } else {
                assert(scratch.capacity == std::bit_ceil(bytes));
            }
            for (int read_case = 0; read_case < 3; ++read_case) {
                std::vector<u8> expected(bytes);
                const auto mapped = read_case == 0 ? bytes : read_case == 1 ? bytes / 2 : 0;
                for (std::size_t i = 0; i < mapped; ++i)
                    expected[i] = static_cast<u8>((17 * i + count) % 251);
                if (mapped) std::memcpy(output, expected.data(), mapped);
                std::memset(output + mapped, 0, bytes - mapped);
                assert(std::memcmp(output, expected.data(), bytes) == 0);
                ++cases;
            }
        }
    }
    std::cout << cases << " read/growth cases; allocation never exceeds 16 MiB\n";
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("renderer", type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    src = args.renderer.read_text()
    match = re.search(r"^    struct IndexScratch \{.*?^    \};", src, re.M | re.S)
    assert match is not None, "production scratch type missing"
    assert "index_scratch.ForOverwrite(bytes)" in src
    assert "std::memset(index_data, 0, bytes);" in src
    with tempfile.TemporaryDirectory() as tmp:
        cpp = Path(tmp) / "scratch.cpp"
        exe = Path(tmp) / "scratch"
        cpp.write_text(SOURCE.replace("SCRATCH_DEFINITION", match[0]))
        cc = [os.environ.get("CXX", "c++"), "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror"]
        if args.sanitize:
            cc += ["-fsanitize=address,undefined", "-fno-pie", "-no-pie"]
        subprocess.run([*cc, str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
