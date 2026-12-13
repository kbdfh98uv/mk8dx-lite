#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile the exact platform helper with a mocked Windows loader and Linux API."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HEADER = "src/suyu_cmd/kr_platform.h"


class ThreadNameTests(unittest.TestCase):
    def test_optional_windows_export_and_unchanged_linux_call(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            subprocess.run(["git", "init", "-q", root], check=True)
            for patch in sorted((ROOT / "patches/suyu").glob("*.patch")):
                subprocess.run(["git", "-C", root, "apply", f"--include={HEADER}", patch],
                               check=True)
            header = (root / HEADER).read_text()
            start = header.index("inline void SetCurrentThreadName(")
            finish = header.index("\n}", start) + len("\n}")
            fixture = r'''
#include <cassert>
#include <cstdlib>
#include <cstring>
#include <cwchar>
#include <string>
#include <vector>
#ifdef MOCK_WIN
#define _WIN32 1
#define WINAPI
using HRESULT = long;
using HANDLE = int;
using HMODULE = int;
using PCWSTR = const wchar_t*;
using FARPROC = void (*)();
std::vector<std::wstring> modules;
std::vector<int> symbols;
std::vector<std::wstring> names;
int mode;
HMODULE GetModuleHandleW(PCWSTR name) {
    modules.emplace_back(name);
    return mode == 3 ? 0 : std::wcscmp(name, L"kernel32.dll") == 0 ? 1 : 2;
}
HANDLE GetCurrentThread() { return 7; }
HRESULT RecordName(HANDLE h, PCWSTR name) {
    assert(h == 7);
    names.emplace_back(name);
    return 0;
}
FARPROC GetProcAddress(HMODULE module, const char* name) {
    assert(std::strcmp(name, "SetThreadDescription") == 0);
    symbols.push_back(module);
    return (mode == 0 && module == 1) || (mode == 1 && module == 2)
               ? reinterpret_cast<FARPROC>(&RecordName) : nullptr;
}
#else
#include <pthread.h>
unsigned calls = 0;
int record_name(pthread_t thread, const char* name) {
    assert(pthread_equal(thread, pthread_self()));
    assert(std::strcmp(name, calls ? "worker" : "renderer") == 0);
    ++calls;
    return 0;
}
#define pthread_setname_np record_name
#endif
/* EXACT_HELPER */
int main() {
#ifdef MOCK_WIN
    mode = std::atoi(std::getenv("MOCK_EXPORT"));
#endif
    SetCurrentThreadName("renderer");
    SetCurrentThreadName("worker");
#ifdef MOCK_WIN
    assert((modules == (mode == 0 ? std::vector<std::wstring>{L"kernel32.dll"}
                                 : std::vector<std::wstring>{L"kernel32.dll", L"kernelbase.dll"})));
    assert((symbols == (mode == 3 ? std::vector<int>{} : mode == 0 ? std::vector<int>{1}
                                                                   : std::vector<int>{1, 2})));
    assert((names == (mode < 2 ? std::vector<std::wstring>{L"renderer", L"worker"}
                               : std::vector<std::wstring>{})));
#else
    assert(calls == 2);
#endif
}
'''
            source = root / "mock.cpp"
            source.write_text(fixture.replace("/* EXACT_HELPER */", header[start:finish]))
            for mock in (False, True):
                binary = root / ("windows-mock" if mock else "linux-mock")
                subprocess.run([os.environ.get("CXX", "c++"), "-std=c++20", "-Werror",
                                "-Wall", "-Wextra", "-pthread", *(["-DMOCK_WIN"] if mock else []),
                                str(source), "-o", str(binary)], check=True)
                for mode in (range(4) if mock else (0,)):
                    subprocess.run([binary], env=dict(os.environ, MOCK_EXPORT=str(mode)), check=True)


if __name__ == "__main__":
    unittest.main()
