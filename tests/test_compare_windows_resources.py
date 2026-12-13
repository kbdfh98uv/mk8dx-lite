# SPDX-License-Identifier: GPL-3.0-or-later
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "tools/compare-windows-resources.py"
spec = importlib.util.spec_from_file_location("win_ab", SCRIPT)
ab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ab)
MIB = 2**20
Q = ab.NS // 4


class ResourcePairTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        self.a, self.b = root / "baseline.jsonl", root / "candidate.jsonl"

    def make(self, samples, ram=128, commit=512, cores=1, read=0):
        return [
            {"schema": "windows-process-resources-v1", "elapsed_ns": t,
             "working_set_bytes": ram * MIB, "peak_working_set_bytes": 99999 * MIB,
             "private_commit_bytes": commit * MIB, "cpu_kernel_ns": 10 + (t * cores) // 4,
             "cpu_user_ns": 20 + (t * cores) * 3 // 4,
             "page_faults_total": t // Q, "read_wall_ns": read, "read_cpu_ns": read // 2}
            for t in samples
        ]

    @staticmethod
    def write(path, rows):
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    def test_matched_windows_and_distinct_memory_counters(self):
        self.write(self.a, self.make(range(0, 3 * ab.NS, Q)))
        self.write(self.b, self.make(range(0, 4 * ab.NS, Q), ram=64, commit=520, cores=2))
        r = ab.compare(self.a, self.b, 0, ab.NS, 2 * ab.NS, 3 * Q)
        self.assertEqual(r["baseline"]["samples"], 9)
        self.assertEqual(r["candidate"]["start_s"], 1)
        d = r["delta_candidate_minus_baseline"]
        self.assertEqual(d["median_working_set_bytes"], -64 * MIB)
        self.assertEqual(d["sampled_peak_working_set_bytes"], -64 * MIB)
        self.assertEqual(d["median_private_commit_bytes"], 8 * MIB)
        self.assertEqual(d["mean_cpu_cores"], 1)
        self.assertEqual(r["candidate"]["sampled_peak_working_set_bytes"], 64 * MIB)

    def test_ignore_boundary_straddles_and_lifetime_peak(self):
        rows = self.make(range(0, ab.NS + 1, Q), read=10_000_000)
        rows[0]["working_set_bytes"] = rows[-1]["working_set_bytes"] = 9 * 2**30
        self.write(self.a, rows)
        r = ab.summarize(self.a, 0, ab.NS, 3 * Q)
        self.assertEqual(r["samples"], 3)
        self.assertEqual(r["sampled_peak_working_set_bytes"], 128 * MIB)
        self.assertEqual(r["median_read_cpu_ms"], 5)

    def test_large_gap_and_partial_window(self):
        for ticks in ((0, Q, 2 * Q, 7 * Q, 8 * Q), (0, Q, 2 * Q)):
            self.write(self.a, self.make(ticks))
            with self.assertRaisesRegex(ValueError, "insufficient coverage"):
                ab.summarize(self.a, 0, 8 * Q, 3 * Q)

    def test_requires_three_points(self):
        self.write(self.a, self.make((0, Q)))
        with self.assertRaisesRegex(ValueError, "fewer than three"):
            ab.summarize(self.a, 0, Q, Q)

    def test_reject_restarted_counters_wrong_schema_or_missing_counter(self):
        for key, value in (("cpu_user_ns", 0), ("elapsed_ns", 0), ("schema", "linux"),
                           ("private_commit_bytes", None)):
            rows = self.make(range(0, ab.NS + 1, Q))
            rows[2][key] = value
            self.write(self.a, rows)
            with self.assertRaisesRegex(ValueError, "baseline.jsonl:3"):
                ab.summarize(self.a, 0, ab.NS, 3 * Q)

    def test_handle_wrapped_faults_as_unknown(self):
        rows = self.make(range(0, ab.NS + 1, Q))
        rows[0]["page_faults_total"] = 2**32 - 1
        self.write(self.a, rows)
        self.write(self.b, self.make(range(0, ab.NS + 1, Q)))
        r = ab.compare(self.a, self.b, 0, 0, ab.NS, 3 * Q)
        self.assertIsNone(r["delta_candidate_minus_baseline"]["page_faults_per_second"])

    def test_reject_hardlink_and_unmatched_cadence(self):
        self.write(self.a, self.make(range(0, ab.NS + 1, Q)))
        # samefile() also works for a symlink/hardlink to the baseline.
        try:
            os.link(self.a, self.b)
        except OSError:
            with self.assertRaisesRegex(ValueError, "independent"):
                ab.compare(self.a, self.a, 0, 0, ab.NS, 3 * Q)
        else:
            with self.assertRaisesRegex(ValueError, "independent"):
                ab.compare(self.a, self.b, 0, 0, ab.NS, 3 * Q)
            self.b.unlink()
        self.write(self.b, self.make(range(0, ab.NS + 1, Q // 2)))
        with self.assertRaisesRegex(ValueError, "cadences differ"):
            ab.compare(self.a, self.b, 0, 0, ab.NS, 3 * Q)

    def test_cli_with_capture_files(self):
        self.write(self.a, self.make(range(0, ab.NS + 1, Q)))
        self.write(self.b, self.make(range(0, ab.NS + 1, Q), commit=64))
        proc = subprocess.run([sys.executable, SCRIPT, self.a, self.b, "--baseline-start", "0",
                               "--candidate-start", "0", "--duration", "1"],
                              check=True, capture_output=True, text=True)
        self.assertEqual(json.loads(proc.stdout)["baseline"]["samples"], 5)


if __name__ == "__main__":
    unittest.main()
