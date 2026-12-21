#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Sample CPU and memory of one existing Windows process without injecting code."""

import argparse
import ctypes as C
import json
import math
from pathlib import Path
import sys
import time

DWORD = C.c_uint32
BOOL = C.c_int32
HANDLE = C.c_void_p
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SYNCHRONIZE = 0x00100000
WAIT_OBJECT_0, WAIT_TIMEOUT = 0, 258


class FileTime(C.Structure):
    _fields_ = [("low", DWORD), ("high", DWORD)]

    @property
    def ns(self):
        return ((self.high << 32) | self.low) * 100


class MemoryCounters(C.Structure):
    _fields_ = [("size", DWORD), ("faults", DWORD)] + [
        (name, C.c_size_t) for name in (
            "peak_working_set", "working_set", "quota_peak_paged_pool", "quota_paged_pool",
            "quota_peak_nonpaged_pool", "quota_nonpaged_pool", "pagefile", "peak_pagefile",
            "private_usage",
        )
    ]


class QpcClock:
    """Absolute Windows QPC nanoseconds; the renderer uses the same origin."""
    def __init__(self, api):
        signature = (C.POINTER(C.c_int64),)
        rate = api.QueryPerformanceFrequency
        self.counter = api.QueryPerformanceCounter
        for function in (rate, self.counter):
            function.argtypes = signature
            function.restype = BOOL
        value = C.c_int64()
        if not rate(C.byref(value)):
            raise C.WinError()
        if value.value <= 0:
            raise OSError("Windows performance counter frequency is invalid")
        self.frequency = value.value
        self.ticks = C.c_int64()
        self._ticks_arg = C.byref(self.ticks)

    def __call__(self):
        if not self.counter(self._ticks_arg):
            raise C.WinError()
        if self.ticks.value <= 0:
            raise OSError("Windows performance counter is invalid")
        return self.ticks.value * 1_000_000_000 // self.frequency


class Process:
    def __init__(self, pid, api):
        self.api = api
        signatures = (
            ("OpenProcess", (DWORD, BOOL, DWORD), HANDLE),
            ("CloseHandle", (HANDLE,), BOOL),
            ("WaitForSingleObject", (HANDLE, DWORD), DWORD),
            ("GetProcessTimes", (HANDLE,) + (C.POINTER(FileTime),) * 4, BOOL),
            ("K32GetProcessMemoryInfo", (HANDLE, C.POINTER(MemoryCounters), DWORD), BOOL),
        )
        for name, args, result in signatures:
            function = getattr(api, name)
            function.argtypes = args
            function.restype = result
        self.handle = api.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, pid)
        if not self.handle:
            raise C.WinError()
        try:
            self.memory = MemoryCounters(size=C.sizeof(MemoryCounters))
            self.times = tuple(FileTime() for _ in range(4))
            # The backing objects live as long as this sampler; reuse their argument wrappers.
            self._time_args = (self.handle, *(C.byref(value) for value in self.times))
            self._memory_args = (self.handle, C.byref(self.memory), self.memory.size)
        except BaseException:
            # __exit__ cannot run when construction fails.
            api.CloseHandle(self.handle)
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.api.CloseHandle(self.handle)

    def exited(self):
        result = self.api.WaitForSingleObject(self.handle, 0)
        if result not in (WAIT_OBJECT_0, WAIT_TIMEOUT):
            raise C.WinError()
        return result == WAIT_OBJECT_0

    def read(self):
        if self.exited():
            return None
        # A retained handle fixes identity even if the PID is later reused.
        m = self.memory
        if not self.api.GetProcessTimes(*self._time_args):
            error = C.WinError()
            if self.exited():
                return None
            raise error
        if not self.api.K32GetProcessMemoryInfo(*self._memory_args):
            error = C.WinError()
            if self.exited():
                return None
            raise error
        if self.exited():
            return None
        created_ns = self.times[0].ns
        if not created_ns:
            raise OSError("Windows process creation time is unavailable")
        return {
            "process_created_filetime_ns": created_ns,
            "working_set_bytes": m.working_set,
            "peak_working_set_bytes": m.peak_working_set,
            "private_commit_bytes": m.private_usage,
            "page_faults_total": m.faults,
            "cpu_kernel_ns": self.times[2].ns,
            "cpu_user_ns": self.times[3].ns,
        }


def capture(process, output, duration_ns, interval_ns, *, clock=time.perf_counter_ns,
            cpu_clock=time.process_time_ns, sleep=time.sleep, qpc_pid=None):
    """Return sample count; sample on a fixed grid without catching up missed slots."""
    # Reuse the compact encoder for the full capture, outside the read timing.
    encode_row = json.JSONEncoder(separators=(",", ":")).encode
    started = clock()
    deadline = started + duration_ns
    count = 0
    while (begin := clock()) < deadline:
        cpu_begin = cpu_clock()
        row = process.read()
        cpu_end = cpu_clock()
        end = clock()
        if row is None:
            break
        midpoint = (begin + end) // 2
        row.update({
            "schema": "windows-process-resources-v1",
            "elapsed_ns": midpoint - started,
            "sampler_interval_ns": interval_ns,
            "read_wall_ns": end - begin,
            "read_cpu_ns": cpu_end - cpu_begin,
        })
        if qpc_pid is not None:
            row.update(pid=qpc_pid, monotonic_ns=midpoint, clock="windows-qpc")
        output.write(encode_row(row) + "\n")
        count += 1
        now = clock()
        target = started + ((now - started) // interval_ns + 1) * interval_ns
        remaining = min(target, deadline) - now
        if remaining > 0:
            sleep(remaining / 1_000_000_000)
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", required=True, type=int, help="engine process ID")
    parser.add_argument("--output", required=True, type=Path, help="new JSONL file")
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--interval", type=float, default=0.25, help="seconds between samples")
    args = parser.parse_args()
    if not 0 < args.pid <= 0xffffffff:
        parser.error("PID must be a positive Windows process ID")
    if not math.isfinite(args.seconds) or not 0 < args.seconds <= 3600:
        parser.error("--seconds must be between 0 and 3600, exclusive of 0")
    if not math.isfinite(args.interval) or not 0.1 <= args.interval <= 60:
        parser.error("--interval must be between 0.1 and 60 seconds")
    if sys.platform != "win32" or C.sizeof(HANDLE) != 8:
        parser.error("requires 64-bit Python on Windows")
    try:
        api = C.WinDLL("kernel32.dll", use_last_error=True)
        clock = QpcClock(api)
        with Process(args.pid, api) as process, args.output.open("x", encoding="utf-8") as file:
            count = capture(process, file, int(args.seconds * 1e9), int(args.interval * 1e9),
                            clock=clock, qpc_pid=args.pid)
    except (OSError, KeyboardInterrupt) as exc:
        print(f"Capture stopped: {exc or 'interrupted'}", file=sys.stderr)
        return 1
    if not count:
        print("No samples. Check that the engine process is still running.", file=sys.stderr)
        return 1
    print(f"Recorded {count} samples")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
