#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile the exact patched Windows Init() against mock Win32 calls.

Usage: python3 tests/test_windows_backing_mapping.py <patched-engine-checkout>
"""

import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

MOCK = r"""
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <type_traits>
#include <vector>
using DWORD = std::uint32_t;
using ULONG64 = std::uint64_t;
using HANDLE = void*;
using u8 = unsigned char;
constexpr auto INVALID_HANDLE_VALUE = static_cast<HANDLE>(nullptr);
constexpr unsigned PAGE_READWRITE = 0x4, PAGE_NOACCESS = 0x1, SEC_COMMIT = 0x8000000;
constexpr unsigned MEM_RESERVE_PLACEHOLDER = 0x40000, MEM_REPLACE_PLACEHOLDER = 0x4000;
constexpr unsigned MEM_RESERVE = 0x2000;
constexpr std::size_t kHandlerTail = 0x10000;
static std::size_t expected_section_size;
static int allocation_failure, releases, backing_calls, alloc_calls, view_calls;
static bool have_dll;
static std::string missing;
static std::vector<std::string> lookups;
static u8 section, arena;
static int backing;
#define LOG_CRITICAL(...) ((void)0)
HANDLE CreateFileMappingW(HANDLE f, void* sa, DWORD flags, DWORD hi, DWORD lo, const wchar_t* n) {
    assert(f == INVALID_HANDLE_VALUE && !sa && !n);
    assert(flags == (PAGE_READWRITE | SEC_COMMIT));
    assert((static_cast<ULONG64>(hi) << 32 | lo) == expected_section_size);
    ++backing_calls;
    return allocation_failure == 1 ? nullptr : &backing;
}
static void* Alloc(HANDLE, void*, size_t, unsigned type, unsigned protect, void*, unsigned) {
    assert(type == (MEM_RESERVE | MEM_RESERVE_PLACEHOLDER) && protect == PAGE_NOACCESS);
    ++alloc_calls;
    if (alloc_calls == 1) return allocation_failure == 2 ? nullptr : &section;
    return allocation_failure == 4 ? nullptr : &arena;
}
static void* Map(HANDLE h, HANDLE, void* p, ULONG64 offset, size_t size, unsigned type,
                 unsigned protect, void*, unsigned) {
    assert(h == &backing && p == &section && offset == 0 && size == expected_section_size);
    assert(type == MEM_REPLACE_PLACEHOLDER && protect == PAGE_READWRITE);
    ++view_calls;
    return allocation_failure == 3 ? nullptr : p;
}
static int Unmap(HANDLE, void*, unsigned) { return 1; }
namespace Common {
class DynamicLibrary {
public:
    bool IsOpen() const { return have_dll; }
    template<class T> bool GetSymbol(const char* name, T* target) {
        lookups.emplace_back(name);
        if (name == missing) return false;
        if constexpr (std::is_same_v<T, decltype(&Alloc)>) {
            assert(std::string(name) == "VirtualAlloc2"); *target = &Alloc;
        } else if constexpr (std::is_same_v<T, decltype(&Map)>) {
            assert(std::string(name) == "MapViewOfFile3"); *target = &Map;
        } else {
            assert(std::string(name) == "UnmapViewOfFile2"); *target = &Unmap;
        }
        return true;
    }
};
}
"""
FIELDS = r"""
    std::size_t backing_size = expected_section_size - kHandlerTail;
    std::size_t virtual_size = 0x20000000;
    HANDLE process{};
    Common::DynamicLibrary kernelbase_dll;
    decltype(&Alloc) pfn_VirtualAlloc2{};
    decltype(&Map) pfn_MapViewOfFile3{};
    decltype(&Unmap) pfn_UnmapViewOfFile2{};
    HANDLE backing_handle{};
    u8* backing_base{};
    u8* virtual_base{};
    void Release() { ++releases; }
};
"""
CASES = r"""
static void reset() {
    allocation_failure = releases = backing_calls = alloc_calls = view_calls = 0;
    lookups.clear();
    missing.clear();
    have_dll = true;
}
int main() {
    const std::vector<std::string> expected = {"VirtualAlloc2", "MapViewOfFile3", "UnmapViewOfFile2"};
    for (const size_t bytes : {0x41000ULL, 0x100000000ULL, 0x123456000ULL}) {
        reset();
        expected_section_size = bytes;
        assert(HostMemoryInit{}.Init());
        assert(lookups == expected);
        assert(backing_calls == 1 && alloc_calls == 2 && view_calls == 1 && releases == 0);
    }
    for (const auto& missing_api : {"", "VirtualAlloc2", "MapViewOfFile3", "UnmapViewOfFile2"}) {
        reset();
        missing = missing_api;
        have_dll = !missing.empty();
        try {
            HostMemoryInit{}.Init();
            assert(false && "missing API must be reported before any allocations");
        } catch (const std::runtime_error& error) {
            const std::string message = error.what();
            assert(message.find("Unsupported Windows memory backend") != std::string::npos);
            assert(message.find(have_dll ? missing : "KernelBase.dll") != std::string::npos);
        }
        assert(!backing_calls && !alloc_calls && !view_calls && !releases);
    }
    for (int step = 1; step <= 4; ++step) {
        reset();
        allocation_failure = step;
        assert(!HostMemoryInit{}.Init());
        assert(releases == (step > 1));
    }
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("patched_source", type=Path)
    args = parser.parse_args()
    source = (args.patched_source / "src/common/host_memory.cpp").read_text(encoding="utf-8")
    resolve = re.search(r"^template <typename T>\nstatic void GetFuncAddress.*?^}", source, re.M | re.S)
    start = source.index("    bool Init() {")
    end = source.index("    ~Impl()", start)
    with tempfile.TemporaryDirectory() as name:
        cpp = Path(name) / "backing.cpp"
        binary = Path(name) / "backing"
        cpp.write_text(MOCK + resolve.group() + "\nstruct HostMemoryInit {\n" + source[start:end]
                       + FIELDS + CASES, encoding="utf-8")
        subprocess.run([os.environ.get("CXX", "c++"), "-std=c++20", "-O2", "-Wall",
                        "-Wextra", "-Werror", "-D_WIN32", str(cpp), "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True)
    print("PASS: three section sizes, four missing API/DLL cases, four allocation failures")


if __name__ == "__main__":
    main()
