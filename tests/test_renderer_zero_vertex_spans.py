"""Exercise the renderer's zero vertex span helper against a synthetic upload ring."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

if __name__ == "__main__":
    source = Path(sys.argv[1]).read_text()
    start = source.index("    std::optional<u64> ZeroVertexOffset(")
    end = source.index("\n    }", start) + len("\n    }")
    assert "off = ZeroVertexOffset(bytes);" in source
    assert "zero_vertex_size = 0;\n        zero_uniform_size = 0;" in source
    fixture = '''
    #include <algorithm>
    #include <array>
    #include <cassert>
    #include <cstdint>
    #include <cstring>
    #include <optional>
    using u64 = std::uint64_t;
    struct Ring {
        std::array<unsigned char, 16384> bytes;
        unsigned char* ring_ptr = bytes.data();
        u64 zero_vertex_size = 0, zero_vertex_offset = 0;
        u64 used = 0, limit = bytes.size(), allocs = 0;
        std::optional<u64> Allocate(u64 size, u64 align) {
            const auto off = (used + align - 1) & ~(align - 1);
            if (off + size > limit) return {};
            used = off + size;
            ++allocs;
            return off;
        }
        void Check(u64 off, u64 n) {
            assert((off & 15) == 0);
            assert(std::all_of(bytes.begin()+off, bytes.begin()+off+n,
                               [](auto b) { return !b; }));
        }
    ''' + source[start:end] + '''
    };
    int main() {
        Ring r;
        r.bytes.fill(0xab);
        assert(r.ZeroVertexOffset() == 0);
        assert(r.ZeroVertexOffset(63) == 0);
        assert(r.ZeroVertexOffset(1024) == 64);
        for (int n=0; n<1024; ++n) {
            const u64 size = 65 + (n * 31) % 960;
            assert(r.ZeroVertexOffset(size) == 64);
            r.Check(64, size);
        }
        assert(r.allocs == 2 && r.used == 1088 && r.bytes[1088] == 0xab);
        r.limit = 1100;
        assert(!r.ZeroVertexOffset(2048));
        assert(r.ZeroVertexOffset(1024) == 64);
        r.limit = r.bytes.size();
        assert(r.ZeroVertexOffset(4096) == 1088);
        assert(r.ZeroVertexOffset(4097) == 5184);
        assert(r.ZeroVertexOffset(4097) == 9296);
        assert(r.ZeroVertexOffset() == 1088);
        r.Check(0, 1088); r.Check(1088, 4096); r.Check(5184, 4097); r.Check(9296, 4097);
        assert(r.bytes[9281] == 0xab && r.bytes[13393] == 0xab);
        r.zero_vertex_size = 0;
        r.used = 14000;
        assert(r.ZeroVertexOffset(17) == 14000);
        r.Check(14000, 17);
        assert(r.bytes[14017] == 0xab);
    }
    '''
    with tempfile.TemporaryDirectory() as td:
        p = Path(td)
        (p / "test.cpp").write_text(fixture)
        for flags in (["-O3"], ["-O1", "-fsanitize=address,undefined", "-no-pie"]):
            subprocess.run([os.environ.get("CXX", "c++"), "-std=c++20", *flags,
                            str(p / "test.cpp"), "-o", str(p / "test")], check=True)
            subprocess.run([str(p / "test")], check=True)
    print("Zero-vertex span checks passed (optimized and ASan/UBSan)")
