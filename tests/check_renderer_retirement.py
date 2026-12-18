"""Run with the path to the patched vk_shadow_backend.cpp."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main(path):
    s = Path(path).read_text()
    lo = s.index("    template <class T>\n    static void RotateRetired(")
    hi = s.index("\n    }", lo) + len("\n    }")
    code = r'''
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <memory>
#include <vector>
using u8 = std::uint8_t;
using std::size_t;
''' + s[lo:hi] + r'''
struct Entry {
    std::unique_ptr<size_t> id;
    char padding[56]{};
};
static_assert(sizeof(Entry) == 64);
int main() {
    std::vector<Entry> prev, curr;
    prev.reserve(8192);
    curr.reserve(8192);
    u8 quiet = 0;
    auto next = [&](size_t n) {
        for (size_t i=0; i<n; ++i) curr.push_back({std::make_unique<size_t>(i)});
        const auto* first = curr.data();
        RotateRetired(prev, curr, quiet);
        assert(curr.empty() && prev.size() == n);
        if (n) assert(prev.data() == first);
        for (size_t i=0; i<n; ++i) assert(*prev[i].id == i);
    };
    for (int i=0; i<15; ++i) next(80);
    assert(quiet == 15 && prev.capacity()+curr.capacity() >= 16384);
    next(257); // Above the low-volume boundary: restart the grace period.
    assert(quiet == 0);
    next(0);  // The previous generation still contains that burst.
    assert(quiet == 0);
    for (int i=0; i<15; ++i) next(0);
    assert(quiet == 15 && prev.capacity()+curr.capacity() >= 16384);
    next(0);
    assert(quiet == 16 && prev.capacity() >= 8192 && curr.capacity() == 0);
    next(32);
    assert(prev.capacity() == 32 && curr.capacity() == 0);
    for (int i=0; i<1000; ++i) next(i % 64);
    assert(quiet == 0 && prev.capacity() <= 128 && curr.capacity() <= 128);
}
'''
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "test.cpp", Path(tmp) / "test"
        src.write_text(code)
        for flags in (["-O3"], ["-O1", "-fsanitize=address,undefined", "-no-pie"]):
            subprocess.run([os.environ.get("CXX", "c++"), "-std=c++20",
                            *flags, str(src), "-o", str(exe)], check=True)
            subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main(sys.argv[1])
