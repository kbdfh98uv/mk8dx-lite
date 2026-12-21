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
        self.assertEqual([r["sampler_interval_ns"] for r in rows], [250_000_000] * 4)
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

    def test_qpc_midpoints_keep_pid_and_original_elapsed_grid(self):
        clock, source = FakeClock(), Mock()
        clock.now = 12_000_000_000

        def read():
            clock.sleep(0.04)
            return {}

        source.read.side_effect = read
        buf = io.StringIO()
        self.assertEqual(metrics.capture(source, buf, 500_000_000, 250_000_000,
                                        clock=clock.clock, sleep=clock.sleep,
                                        cpu_clock=clock.clock, qpc_pid=42), 2)
        rows = [json.loads(line) for line in buf.getvalue().splitlines()]
        self.assertEqual([r["elapsed_ns"] for r in rows], [20_000_000, 270_000_000])
        self.assertEqual([r["monotonic_ns"] for r in rows], [12_020_000_000, 12_270_000_000])
        self.assertEqual([(r["pid"], r["clock"]) for r in rows], [(42, "windows-qpc")] * 2)

    def test_reused_encoder_preserves_compact_jsonl(self):
        for pid in (None, 42):
            with self.subTest(pid=pid):
                clock, buf = FakeClock(), io.StringIO()
                clock.now = 12_000_000_000
                samples = [
                    {"private_commit_bytes": 1 << 35, "note": "test \u2603\n"},
                    {"private_commit_bytes": 1 << 36, "note": "test \u00f1"},
                ]
                source = Mock()
                source.read.side_effect = [dict(row) for row in samples]
                n = metrics.capture(source, buf, 500_000_000, 250_000_000,
                                    clock=clock.clock, sleep=clock.sleep,
                                    cpu_clock=clock.clock, qpc_pid=pid)
                self.assertEqual(n, 2)
                lines = []
                for i, row in enumerate(samples):
                    elapsed = i * 250_000_000
                    row.update(schema="windows-process-resources-v1", elapsed_ns=elapsed,
                               sampler_interval_ns=250_000_000, read_wall_ns=0, read_cpu_ns=0)
                    if pid is not None:
                        row.update(pid=pid, monotonic_ns=12_000_000_000 + elapsed,
                                   clock="windows-qpc")
                    lines.append(json.dumps(row, separators=(",", ":")) + "\n")
                self.assertEqual(buf.getvalue(), "".join(lines))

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
            created._obj.high = 12345
            created._obj.low = 678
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
        self.assertEqual(row["process_created_filetime_ns"], ((12345 << 32) + 678) * 100)
        self.api.GetProcessTimes.assert_called_once()
        self.assertEqual(row["cpu_kernel_ns"], ((2 << 32) + 42) * 100)
        self.assertEqual(row["cpu_user_ns"], 3500)
        self.assertEqual(row["page_faults_total"], 33)

    def test_constructor_releases_handle_when_preparing_read_arguments_fails(self):
        # Fail after preparing the FILETIME arguments, while retaining the original error.
        for failure in (MemoryError("allocation failed"), KeyboardInterrupt()):
            with self.subTest(failure=type(failure).__name__):
                self.api.reset_mock()
                with patch.object(C, "byref", side_effect=[None] * 4 + [failure]):
                    with self.assertRaises(type(failure)) as raised:
                        metrics.Process(8, self.api)
                self.assertIs(raised.exception, failure)
                self.api.CloseHandle.assert_called_once_with(17)

    def test_constructor_does_not_close_if_open_fails(self):
        self.api.OpenProcess.return_value = None
        with patch.object(C, "WinError", return_value=OSError("open denied"), create=True):
            with self.assertRaisesRegex(OSError, "open denied"):
                metrics.Process(8, self.api)
        self.api.CloseHandle.assert_not_called()

    def test_reused_read_arguments_still_report_fresh_values(self):
        self.api.GetProcessTimes.return_value = True

        def get_memory(handle, pointer, size):
            pointer._obj.working_set += 4
            return True

        self.api.K32GetProcessMemoryInfo.side_effect = get_memory
        with metrics.Process(8, self.api) as process:
            process.times[0].low = 1
            self.assertEqual(process.read()["working_set_bytes"], 4)
            self.assertEqual(process.read()["working_set_bytes"], 8)
        for method in (self.api.GetProcessTimes, self.api.K32GetProcessMemoryInfo):
            first, second = method.call_args_list
            for a, b in zip(first.args[1:], second.args[1:]):
                self.assertIs(a, b)

    def test_malformed_or_denied_sample_is_not_zero(self):
        self.api.GetProcessTimes.return_value = True
        self.api.K32GetProcessMemoryInfo.return_value = False
        with patch.object(C, "WinError", return_value=OSError("read denied"), create=True):
            with self.assertRaisesRegex(OSError, "read denied"), metrics.Process(8, self.api) as process:
                process.read()
        self.api.CloseHandle.assert_called_once_with(17)

    def test_missing_creation_time_stops_new_capture(self):
        self.api.GetProcessTimes.return_value = True
        self.api.K32GetProcessMemoryInfo.return_value = True
        with self.assertRaisesRegex(OSError, "creation time is unavailable"), metrics.Process(8, self.api) as process:
            process.read()

    def test_process_exit_with_handle_and_query_race(self):
        self.api.WaitForSingleObject.side_effect = [metrics.WAIT_TIMEOUT, metrics.WAIT_OBJECT_0]
        self.api.GetProcessTimes.return_value = False
        with patch.object(C, "WinError", return_value=OSError("terminated"), create=True):
            with metrics.Process(8, self.api) as process:
                self.assertIsNone(process.read())
        self.api.K32GetProcessMemoryInfo.assert_not_called()


class QpcTests(unittest.TestCase):
    def test_floor_conversion_and_frequency_cached(self):
        api = Mock()
        frequency = 3_579_545
        ticks = iter([8_000_000_000_003, 8_000_000_000_004])

        def rate(out):
            out._obj.value = frequency
            return True

        def next_stamp(out):
            out._obj.value = next(ticks)
            return True

        api.QueryPerformanceFrequency.side_effect = rate
        api.QueryPerformanceCounter.side_effect = next_stamp
        clock = metrics.QpcClock(api)
        self.assertEqual(clock(), 8_000_000_000_003 * 1_000_000_000 // frequency)
        self.assertEqual(clock(), 8_000_000_000_004 * 1_000_000_000 // frequency)
        api.QueryPerformanceFrequency.assert_called_once()
        first, second = api.QueryPerformanceCounter.call_args_list
        self.assertIs(first.args[0], second.args[0])

    def test_failed_or_invalid_clock_is_not_published(self):
        api = Mock()
        api.QueryPerformanceFrequency.return_value = False
        with patch.object(C, "WinError", return_value=OSError("counter failed"), create=True):
            with self.assertRaisesRegex(OSError, "counter failed"):
                metrics.QpcClock(api)
            api.QueryPerformanceFrequency.return_value = True
            with self.assertRaisesRegex(OSError, "frequency is invalid"):
                metrics.QpcClock(api)

            def rate(out):
                out._obj.value = 10_000_000
                return True

            api.QueryPerformanceFrequency.side_effect = rate
            clock = metrics.QpcClock(api)
            api.QueryPerformanceCounter.return_value = False
            with self.assertRaisesRegex(OSError, "counter failed"):
                clock()
            api.QueryPerformanceCounter.return_value = True
            with self.assertRaisesRegex(OSError, "counter is invalid"):
                clock()


@unittest.skipUnless(sys.platform == "win32" and C.sizeof(C.c_void_p) == 8,
                     "64-bit Windows-only live counter smoke test")
class WindowsTests(unittest.TestCase):
    def test_capture_current_process(self):
        import os
        pid = os.getpid()
        api = C.WinDLL("kernel32.dll", use_last_error=True)
        clock = metrics.QpcClock(api)
        before = clock()
        with metrics.Process(pid, api) as process:
            buf = io.StringIO()
            self.assertGreater(metrics.capture(process, buf, 80_000_000, 100_000_000,
                                               clock=clock, qpc_pid=pid), 0)
            row = json.loads(buf.getvalue().splitlines()[0])
            self.assertEqual(row["pid"], pid)
            self.assertEqual(row["clock"], "windows-qpc")
            self.assertLessEqual(before, row["monotonic_ns"])
            self.assertLessEqual(row["monotonic_ns"], clock())
            self.assertGreater(row["process_created_filetime_ns"], 0)
            self.assertGreater(row["working_set_bytes"], 0)
            self.assertGreater(row["private_commit_bytes"], 0)
            self.assertGreaterEqual(row["peak_working_set_bytes"], row["working_set_bytes"])


if __name__ == "__main__":
    unittest.main()
