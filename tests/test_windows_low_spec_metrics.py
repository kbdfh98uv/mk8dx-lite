# SPDX-License-Identifier: GPL-3.0-or-later
import ctypes as C
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

SCRIPT = Path(__file__).resolve().parents[1] / "tools/windows-low-spec-metrics.py"
spec = importlib.util.spec_from_file_location("windows_metrics", SCRIPT)
metrics = importlib.util.module_from_spec(spec)
spec.loader.exec_module(metrics)


class FakeClock:
    def __init__(self):
        self.now = 0

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += round(seconds * 1e9)


class CaptureTests(unittest.TestCase):
    def run_capture(self, source, clock):
        buf = io.StringIO()
        n = metrics.capture(source, buf, 1_000_000_000, 250_000_000,
                            clock=clock.clock, sleep=clock.sleep, cpu_clock=clock.clock)
        rows = [json.loads(line) for line in buf.getvalue().splitlines()]
        self.assertEqual(n, len(rows))
        return rows

    def test_cadence_and_distinct_memory_units(self):
        source = Mock()
        source.read.return_value = {"working_set_bytes": 16384, "private_commit_bytes": 32768}
        rows = self.run_capture(source, FakeClock())
        self.assertEqual([r["elapsed_ns"] for r in rows], [0, 250_000_000, 500_000_000, 750_000_000])
        self.assertEqual(rows[0]["schema"], "windows-process-resources-v1")
        self.assertEqual(rows[0]["private_commit_bytes"], 32768)
        self.assertEqual(rows[0]["working_set_bytes"], 16384)
        self.assertNotIn("swap_kib", rows[0])
        self.assertNotIn("pss_kib", rows[0])

    def test_sampler_skips_overrun(self):
        clock, source = FakeClock(), Mock()

        def slow_read():
            clock.sleep(0.4)
            return {}

        source.read.side_effect = slow_read
        rows = self.run_capture(source, clock)
        self.assertEqual([r["elapsed_ns"] for r in rows], [200_000_000, 700_000_000])
        self.assertEqual([r["read_wall_ns"] for r in rows], [400_000_000] * 2)

    def test_exit_is_not_zero_measurement(self):
        source = Mock()
        source.read.side_effect = [{"private_commit_bytes": 5}, None]
        self.assertEqual(len(self.run_capture(source, FakeClock())), 1)


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.api.OpenProcess.return_value = 17
        self.api.WaitForSingleObject.return_value = metrics.WAIT_TIMEOUT

    def test_handle_layout_and_unit_conversion(self):
        def get_times(handle, created, exited, kernel, user):
            self.assertEqual(handle, 17)
            kernel._obj.high = 2
            kernel._obj.low = 42
            user._obj.low = 35
            return True

        def get_memory(handle, pointer, size):
            self.assertEqual(handle, 17)
            self.assertEqual(size, C.sizeof(metrics.MemoryCounters))
            self.assertEqual(pointer._obj.size, size)
            pointer._obj.working_set = 71
            pointer._obj.private_usage = 1 << 35
            pointer._obj.faults = 33
            pointer._obj.pagefile = 99
            return True

        self.api.GetProcessTimes.side_effect = get_times
        self.api.K32GetProcessMemoryInfo.side_effect = get_memory
        with metrics.Process(8, self.api) as process:
            self.api.OpenProcess.assert_called_once_with(0x00101000, False, 8)
            row = process.read()
        self.api.CloseHandle.assert_called_once_with(17)
        self.assertEqual(row["private_commit_bytes"], 1 << 35)
        self.assertEqual(row["working_set_bytes"], 71)
        self.assertEqual(row["cpu_kernel_ns"], ((2 << 32) + 42) * 100)
        self.assertEqual(row["cpu_user_ns"], 3500)
        self.assertEqual(row["page_faults_total"], 33)

    def test_malformed_or_denied_sample_is_not_zero(self):
        self.api.GetProcessTimes.return_value = True
        self.api.K32GetProcessMemoryInfo.return_value = False
        with patch.object(C, "WinError", return_value=OSError("read denied"), create=True):
            with self.assertRaisesRegex(OSError, "read denied"), metrics.Process(8, self.api) as process:
                process.read()
        self.api.CloseHandle.assert_called_once_with(17)

    def test_process_exit_with_handle_and_query_race(self):
        self.api.WaitForSingleObject.side_effect = [metrics.WAIT_TIMEOUT, metrics.WAIT_OBJECT_0]
        self.api.GetProcessTimes.return_value = False
        with patch.object(C, "WinError", return_value=OSError("terminated"), create=True):
            with metrics.Process(8, self.api) as process:
                self.assertIsNone(process.read())
        self.api.K32GetProcessMemoryInfo.assert_not_called()


@unittest.skipUnless(sys.platform == "win32" and C.sizeof(C.c_void_p) == 8,
                     "64-bit Windows-only live counter smoke test")
class WindowsTests(unittest.TestCase):
    def test_capture_current_process(self):
        import os
        with metrics.Process(os.getpid(), C.WinDLL("kernel32.dll", use_last_error=True)) as process:
            buf = io.StringIO()
            self.assertGreater(metrics.capture(process, buf, 80_000_000, 100_000_000), 0)
            row = json.loads(buf.getvalue().splitlines()[0])
            self.assertGreater(row["working_set_bytes"], 0)
            self.assertGreater(row["private_commit_bytes"], 0)
            self.assertGreaterEqual(row["peak_working_set_bytes"], row["working_set_bytes"])


if __name__ == "__main__":
    unittest.main()
