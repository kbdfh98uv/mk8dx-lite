#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Probe the current Windows PC's engine memory APIs without game data."""

import ctypes as C
import json
import sys

SIZE = 64 * 1024
INVALID_HANDLE_VALUE = C.c_void_p(-1).value
PAGE_READWRITE, PAGE_NOACCESS, SEC_COMMIT = 0x4, 0x1, 0x8000000
MEM_RESERVE, MEM_RELEASE = 0x2000, 0x8000
MEM_RESERVE_PLACEHOLDER, MEM_REPLACE_PLACEHOLDER = 0x40000, 0x4000
MEM_PRESERVE_PLACEHOLDER = 0x2
DWORD, BOOL, HANDLE = C.c_uint32, C.c_int32, C.c_void_p
ULONG64, SIZE_T = C.c_uint64, C.c_size_t


class ProbeFailure(RuntimeError):
    pass


def bind(kernel, base):
    signatures = [
        (kernel, "CreateFileMappingW", HANDLE, (HANDLE, HANDLE, DWORD, DWORD, DWORD, HANDLE)),
        (kernel, "GetCurrentProcess", HANDLE, ()),
        (kernel, "VirtualFree", BOOL, (HANDLE, SIZE_T, DWORD)),
        (kernel, "CloseHandle", BOOL, (HANDLE,)),
        (base, "VirtualAlloc2", HANDLE, (HANDLE, HANDLE, SIZE_T, DWORD, DWORD, HANDLE, DWORD)),
        (base, "MapViewOfFile3", HANDLE,
         (HANDLE, HANDLE, HANDLE, ULONG64, SIZE_T, DWORD, DWORD, HANDLE, DWORD)),
        (base, "UnmapViewOfFile2", BOOL, (HANDLE, HANDLE, DWORD)),
    ]
    api = {}
    for dll, name, result, params in signatures:
        if not hasattr(dll, name):
            raise ProbeFailure(f"missing Windows API: {name}")
        function = getattr(dll, name)
        function.restype, function.argtypes = result, params
        api[name] = function
    return api


def probe(api, at, error_code):
    """Test two local views, preserve a placeholder, then map it again."""
    def checked(name, *args):
        result = api[name](*args)
        if not result:
            raise ProbeFailure(f"{name} failed (Win32 error {error_code()})")
        return result

    process = checked("GetCurrentProcess")
    section = checked("CreateFileMappingW", INVALID_HANDLE_VALUE, None, PAGE_READWRITE | SEC_COMMIT,
                      0, SIZE, None)
    # Keep a cleanup record immediately after each successful allocation/mapping.
    slots = {}
    failure, cleanup = None, []

    def reserve():
        address = checked("VirtualAlloc2", process, None, SIZE, MEM_RESERVE | MEM_RESERVE_PLACEHOLDER,
                          PAGE_NOACCESS, None, 0)
        if address in slots:
            raise ProbeFailure("two placeholders unexpectedly use the same address")
        slots[address] = False
        return address

    def replace(address):
        view = checked("MapViewOfFile3", section, process, address, 0, SIZE, MEM_REPLACE_PLACEHOLDER,
                       PAGE_READWRITE, None, 0)
        slots[view] = True
        if view != address:
            raise ProbeFailure("MapViewOfFile3 did not use the requested placeholder")

    def check(operation, *args):
        try:
            checked(operation, *args)
        except ProbeFailure as exc:
            cleanup.append(str(exc))

    try:
        a, b = reserve(), reserve()
        replace(a)
        replace(b)
        at(a).value = 0x4B415254
        if at(b).value != 0x4B415254:
            raise ProbeFailure("second view does not observe writes from the first")
        checked("UnmapViewOfFile2", process, b, MEM_PRESERVE_PLACEHOLDER)
        slots[b] = False
        replace(b)
        at(b).value = 0x52414345
        if at(a).value != 0x52414345:
            raise ProbeFailure("remapped view does not share writes with the first")
    except ProbeFailure as exc:
        failure = exc
    finally:
        for address, mapped in reversed(list(slots.items())):
            if mapped:
                check("UnmapViewOfFile2", process, address, 0)
            else:
                check("VirtualFree", address, 0, MEM_RELEASE)
        check("CloseHandle", section)
    if failure or cleanup:
        raise ProbeFailure("; ".join(([str(failure)] if failure else []) + cleanup))


def main():
    def emit(status, detail):
        print(json.dumps({"probe": "windows-backing-memory-v1", "status": status, "detail": detail}))

    if sys.platform != "win32" or C.sizeof(HANDLE) != 8:
        emit("not-run", "requires 64-bit Python on Windows")
        return 2
    try:
        kernel = C.WinDLL("kernel32.dll", use_last_error=True)
        base = C.WinDLL("kernelbase.dll", use_last_error=True)
        probe(bind(kernel, base), C.c_uint32.from_address, C.get_last_error)
    except (OSError, ProbeFailure) as exc:
        emit("failed", str(exc))
        return 1
    emit("passed", "shared writes and remapping at the same address")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
