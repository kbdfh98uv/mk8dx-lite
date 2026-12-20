# SPDX-License-Identifier: GPL-3.0-or-later
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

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

    def qpc_inputs(self):
        present_a = self.a.with_suffix(".csv")
        present_b = self.b.with_suffix(".csv")
        for log, present, pid, origin, offset, frame, default in (
            (self.a, present_a, 12, 17 * ab.NS, Q, 40, 16),
            (self.b, present_b, 32, 98 * ab.NS, 3 * Q, 90, 22),
        ):
            rows = self.make(range(0, 3 * ab.NS, Q), read=4_000_000)
            rows[0]["elapsed_ns"] = 2_000_000  # first read starts at the capture origin
            for row in rows:
                row.update(clock="windows-qpc", pid=pid, monotonic_ns=origin + row["elapsed_ns"])
            self.write(log, rows)
            start = origin + offset
            stamp = start
            csv = ["frame,interval_ms,monotonic_ns,pid", f"{frame},999,{stamp},{pid}"]
            for j in range(1, 80):
                interval = 55 if j == 5 else default
                stamp += interval * 1_000_000
                csv.append(f"{frame+j},{interval},{stamp},{pid}")
            present.write_text("\n".join(csv) + "\n", encoding="utf-8")
        return present_a, present_b

    def test_reject_duplicate_resource_fields_in_either_capture(self):
        self.qpc_inputs()
        for path in (self.a, self.b):
            original = path.read_text()
            for field in ("elapsed_ns", "working_set_bytes", "pid", "read_wall_ns"):
                with self.subTest(path=path.name, field=field):
                    path.write_text(original.replace("{", f'{{"{field}":0,', 1))
                    with self.assertRaisesRegex(ValueError, f"duplicate resource field: {field}"):
                        ab.compare(self.a, self.b, Q, 3 * Q, ab.NS, ab.NS // 2)
            path.write_text(original)

    def test_reject_ambiguous_present_columns_and_ragged_rows(self):
        a, _ = self.qpc_inputs()
        rows = a.read_text().splitlines()
        for header in ("pid", "interval_ms", "texture_batch_mib", ""):
            with self.subTest(header=header):
                # The final pid and interval match the original; malformed
                # duplicates must fail rather than silently overriding them.
                with_duplicate = [rows[0] + "," + header] + [
                    row + "," + (row.split(",")[rows[0].split(",").index(header)]
                                 if header in rows[0].split(",") else "0")
                    for row in rows[1:]
                ]
                if header == "texture_batch_mib":
                    with_duplicate = [with_duplicate[0] + "," + header] + [
                        row + ",0" for row in with_duplicate[1:]
                    ]
                a.write_text("\n".join(with_duplicate) + "\n")
                with self.assertRaisesRegex(ValueError, "duplicate or empty present column"):
                    ab.present_window(a, 40, ab.NS)
        for malformed in ("extra", "short"):
            with self.subTest(malformed=malformed):
                # An optional field must still occupy its own column, even
                # when unused by the comparator.
                modified = [rows[0] + ",optional"] + [row + ",x" for row in rows[1:]]
                modified[2] = modified[2] + ",unexpected" if malformed == "extra" else rows[2]
                a.write_text("\n".join(modified) + "\n")
                with self.assertRaisesRegex(ValueError, "wrong number of fields"):
                    ab.present_window(a, 40, ab.NS)
        a.write_text("\n".join([rows[0] + ",optional"] + [row + "," for row in rows[1:]]) + "\n")
        self.assertGreater(ab.present_window(a, 40, ab.NS)[2]["intervals"], 3)

    def test_qpc_cli_aligns_different_origins_and_excludes_first_interval(self):
        a, b = self.qpc_inputs()
        run = subprocess.run([sys.executable, SCRIPT, self.a, self.b,
                              "--baseline-present", a, "--candidate-present", b,
                              "--baseline-first-frame", "40", "--candidate-first-frame", "90",
                              "--duration", "1"], capture_output=True, text=True, check=True)
        r = json.loads(run.stdout)
        self.assertEqual(r["baseline"]["start_s"], 0.25)
        self.assertEqual(r["candidate"]["start_s"], 0.75)
        self.assertEqual(r["baseline"]["samples"], 3)
        for label, count in (("baseline", 31), ("candidate", 23)):
            usage = r[label]
            cpu = usage["engine_cpu_per_present"]
            self.assertEqual(usage["cpu_sampled_ns"], 500_000_000)
            self.assertEqual(cpu["completed_intervals"], count)
            self.assertEqual(cpu["sampled_window_share"], 0.5)
            self.assertAlmostEqual(cpu["cpu_ms_per_completion"], 500 / count)
        p = r["present"]
        self.assertFalse(p["process_lifetimes_checked"])
        self.assertEqual(p["baseline"]["p99_ms"], 55)
        self.assertEqual(p["candidate"]["median_ms"], 22)
        self.assertEqual(p["delta_candidate_minus_baseline_ms"]["p95_ms"], 6)
        self.assertEqual(p["baseline"]["longest_observed_slow_streak_30hz_ms"], 55)
        self.assertEqual(p["delta_candidate_minus_baseline_ms"]["longest_observed_slow_streak_30hz_ms"], 0)

    def test_elapsed_pair_checks_lifetimes_with_monotonic_counters(self):
        left = self.make(range(0, 2 * ab.NS, Q))
        right = self.make(range(0, 2 * ab.NS, Q), ram=96)
        birth = 1_340_000_000_000_000_000
        for rows, created in ((left, birth), (right, birth + 100)):
            for row in rows:
                row.update(pid=12, process_created_filetime_ns=created)
        self.write(self.a, left)
        self.write(self.b, right)
        args = (self.a, self.b, 0, 0, ab.NS, Q)
        self.assertEqual(ab.compare(*args)["candidate"]["median_working_set_bytes"], 96 * MIB)

        # A splice outside the measured window still invalidates the capture.
        for key, value in (("pid", 13), ("pid", None), ("process_created_filetime_ns", birth)):
            with self.subTest(key=key, value=value):
                changed = [dict(r) for r in right]
                if value is None:
                    del changed[-1][key]
                else:
                    changed[-1][key] = value
                self.write(self.b, changed)
                with self.assertRaisesRegex(ValueError, "changes or is missing"):
                    ab.compare(*args)

        for row in right:
            row["process_created_filetime_ns"] = birth
        self.write(self.b, right)
        with self.assertRaisesRegex(ValueError, "same process lifetime"):
            ab.compare(*args)

    def test_cpu_window_boundary_and_no_completions_during_stall(self):
        a, b = self.qpc_inputs()
        cases = ((self.a, a, 12, 17 * ab.NS, 40),
                 (self.b, b, 32, 98 * ab.NS, 90))
        for log, csv, pid, origin, frame in cases:
            offset = Q
            rows = self.make([offset + t * 1_000_000 for t in (16, 40, 64)])
            for row in rows:
                row.update(clock="windows-qpc", pid=pid, monotonic_ns=origin + row["elapsed_ns"])
            self.write(log, rows)
            rows = ["frame,interval_ms,monotonic_ns,pid"]
            timestamp = origin + offset
            durations = [0, 16, 16, 16, 16, 600]
            for j, duration in enumerate(durations):
                timestamp += duration * 1_000_000
                rows.append(f"{frame+j},{duration or 999},{timestamp},{pid}")
            csv.write_text("\n".join(rows) + "\n", encoding="utf-8")

        exact = ab.compare_present(self.a, self.b, a, b, 40, 90, 64_000_000, Q)
        for label in ("baseline", "candidate"):
            cpu = exact[label]["engine_cpu_per_present"]
            self.assertEqual(cpu["completed_intervals"], 3)  # 32, 48, 64, not 16
            self.assertAlmostEqual(cpu["cpu_ms_per_completion"], 16)
        for log, _, pid, origin, _ in cases:
            rows = self.make([Q + t * 1_000_000 for t in (100, 200, 300, 400)])
            for row in rows:
                row.update(clock="windows-qpc", pid=pid, monotonic_ns=origin + row["elapsed_ns"])
            self.write(log, rows)
        report = ab.compare_present(self.a, self.b, a, b, 40, 90, 550_000_000, Q)
        for label in ("baseline", "candidate"):
            self.assertEqual(report[label]["engine_cpu_per_present"]["completed_intervals"], 0)
            self.assertIsNone(report[label]["engine_cpu_per_present"]["cpu_ms_per_completion"])

    def test_sampler_tail_limit_on_elapsed_and_present_paths(self):
        a, b = self.qpc_inputs()
        rows = list(ab.capture_rows(self.b))
        rows[3]["read_wall_ns"] = 400_000_000  # straddles candidate start, excluded
        rows[4]["read_wall_ns"] = 9_000_000  # inside the same window as faster reads
        self.write(self.b, rows)
        args = (self.a, self.b, a, b, 40, 90, ab.NS, Q)
        r = ab.compare_present(*args, max_sampler_p95_ms=9)
        self.assertEqual(r["baseline"]["p95_read_wall_ms"], 4)
        self.assertEqual(r["candidate"]["median_read_wall_ms"], 4)
        self.assertEqual(r["candidate"]["p95_read_wall_ms"], 9)
        self.assertEqual(r["baseline"]["boundary_read_overhead"],
                         {"samples": 2, "overlap_ms": 4, "max_overlap_ms": 2})
        self.assertEqual(r["candidate"]["boundary_read_overhead"],
                         {"samples": 2, "overlap_ms": 202, "max_overlap_ms": 200})
        with self.assertRaisesRegex(ValueError, "candidate sampler p95 9 ms exceeds 8 ms"):
            ab.compare_present(*args, max_sampler_p95_ms=8)
        cmd = [sys.executable, SCRIPT, self.a, self.b, "--baseline-start", ".25",
               "--candidate-start", ".75", "--duration", "1", "--max-sampler-p95-ms"]
        refused = subprocess.run([*cmd, "8"], capture_output=True, text=True)
        self.assertEqual(refused.returncode, 1)
        self.assertIn("candidate sampler p95 9 ms exceeds 8 ms", refused.stderr)
        for invalid in ("0", "nan", "inf", "-1"):
            with self.subTest(invalid=invalid):
                refused = subprocess.run([*cmd, invalid], capture_output=True, text=True)
                self.assertEqual(refused.returncode, 1)
                self.assertIn("maximum sampler p95 must be positive and finite", refused.stderr)

    def test_qpc_requires_independent_launches_even_with_reused_pid(self):
        a, b = self.qpc_inputs()
        rows_a, rows_b = (list(ab.capture_rows(path)) for path in (self.a, self.b))
        for rows, birth in ((rows_a, 1_340_000_000_000_000_000), (rows_b, 1_340_000_000_100_000_000)):
            for row in rows:
                row.update(pid=12, process_created_filetime_ns=birth)
        self.write(self.a, rows_a)
        self.write(self.b, rows_b)
        b.write_text(b.read_text().replace(",32\n", ",12\n"))
        pair = ab.compare_present(self.a, self.b, a, b, 40, 90, ab.NS, 3 * Q)
        self.assertTrue(pair["present"]["process_lifetimes_checked"])
        for row in rows_b:
            row["process_created_filetime_ns"] = rows_a[0]["process_created_filetime_ns"]
        self.write(self.b, rows_b)
        with self.assertRaisesRegex(ValueError, "same process lifetime"):
            ab.compare_present(self.a, self.b, a, b, 40, 90, ab.NS, 3 * Q)

    def test_qpc_rejects_changed_missing_and_malformed_process_birth(self):
        a, b = self.qpc_inputs()
        rows = list(ab.capture_rows(self.b))
        birth = 1_340_000_000_000_000_000
        field = "process_created_filetime_ns"
        for row in rows:
            row[field] = birth
        self.write(self.b, rows)
        pair = ab.compare_present(self.a, self.b, a, b, 40, 90, ab.NS, 3 * Q)
        self.assertFalse(pair["present"]["process_lifetimes_checked"])
        for value, error in ((birth + 100, "changes or is missing"), (None, "changes or is missing"),
                             (True, "invalid process creation time"), (birth + 1, "invalid process creation time")):
            with self.subTest(value=value):
                if value is None:
                    rows[1].pop(field)
                else:
                    rows[1][field] = value
                self.write(self.b, rows)
                with self.assertRaisesRegex(ValueError, error):
                    ab.compare_present(self.a, self.b, a, b, 40, 90, ab.NS, 3 * Q)
                rows[1][field] = birth

    def test_trailing_stall_is_reported_separately_from_matched_frame_stats(self):
        a, b = self.qpc_inputs()
        lines = a.read_text().splitlines()
        start = int(lines[1].split(",")[2])
        inside = [r for r in lines[1:] if int(r.split(",")[2]) <= start + ab.NS]
        last_frame, _, last, pid = map(int, inside[-1].split(","))
        next_row = f"{last_frame + 1},240,{last + 240_000_000},{pid}"
        a.write_text("\n".join([lines[0], *inside, next_row]) + "\n")
        pair = ab.compare_present(self.a, self.b, a, b, 40, 90, ab.NS, 3 * Q)
        frames = pair["present"]["baseline"]
        self.assertEqual(frames["last_frame"], last_frame)
        self.assertEqual(frames["max_complete_interval_ms"], 55)
        self.assertEqual(frames["over_50_ms"]["intervals"], 1)
        self.assertEqual(frames["trailing_partial_interval"], {
            "ending_frame": last_frame + 1, "recorded_interval_ms": 240,
            "inside_window_ms": (start + ab.NS - last) / 1e6,
        })

    def test_severe_trailing_stall_does_not_discard_the_pair(self):
        a, b = self.qpc_inputs()
        lines = a.read_text().splitlines()
        start = int(lines[1].split(",")[2])
        inside = [r for r in lines[1:] if int(r.split(",")[2]) <= start + 550_000_000]
        last_frame, _, last, pid = map(int, inside[-1].split(","))
        self.assertGreater(start + ab.NS - last, 250_000_000)
        # 3 ms skew between the separately captured interval and QPC timestamp.
        next_row = f"{last_frame + 1},697,{last + 700_000_000},{pid}"
        a.write_text("\n".join([lines[0], *inside, next_row]) + "\n")
        pair = ab.compare_present(self.a, self.b, a, b, 40, 90, ab.NS, 3 * Q)
        frames = pair["present"]["baseline"]
        self.assertEqual(frames["last_frame"], last_frame)
        self.assertEqual(frames["p99_ms"], 55)
        self.assertEqual(frames["max_observed_present_gap_ms"], (start + ab.NS - last) / 1e6)
        other = pair["present"]["candidate"]["observed_excess_over_30hz_ms"]
        self.assertLess(other, frames["observed_excess_over_30hz_ms"])
        self.assertAlmostEqual(pair["present"]["delta_candidate_minus_baseline_ms"]
                               ["observed_excess_over_30hz_ms"],
                               other - frames["observed_excess_over_30hz_ms"], places=6)
        self.assertEqual(frames["max_complete_interval_ms"], 55)
        self.assertEqual(frames["trailing_partial_interval"], {
            "ending_frame": last_frame + 1, "recorded_interval_ms": 697,
            "inside_window_ms": (start + ab.NS - last) / 1e6,
        })

    def test_present_rejects_inconsistent_complete_and_overlapping_intervals(self):
        a, _ = self.qpc_inputs()
        rows = a.read_text().splitlines()
        end = int(rows[1].split(",")[2]) + ab.NS
        trailing = next(i for i, line in enumerate(rows[2:], 2)
                        if int(line.split(",")[2]) > end)
        for row, interval in ((2, 90), (2, 2), (trailing, 300)):
            with self.subTest(row=row, interval=interval):
                fields = rows[row].split(",")
                fields[1] = str(interval)
                changed = rows.copy()
                changed[row] = ",".join(fields)
                a.write_text("\n".join(changed) + "\n")
                with self.assertRaisesRegex(ValueError, "interval disagrees with Windows QPC"):
                    ab.present_window(a, 40, ab.NS)

    def test_present_keeps_real_complete_stall_with_small_clock_skew(self):
        a, _ = self.qpc_inputs()
        rows = a.read_text().splitlines()
        frame, _, stamp, pid = map(int, rows[1].split(","))
        start = stamp
        result = rows[:2]
        for j in range(1, 40):
            reported, qpc = (247, 250) if j == 4 else (25, 25)
            stamp += qpc * 1_000_000
            result.append(f"{frame+j},{reported},{stamp},{pid}")
        a.write_text("\n".join(result) + "\n")
        _, qpc_start, measured = ab.present_window(a, 40, ab.NS)
        self.assertEqual(qpc_start, start)
        self.assertEqual(measured["p99_ms"], 250)
        self.assertEqual(measured["max_complete_interval_ms"], 250)
        self.assertEqual(measured["max_observed_present_gap_ms"], 250)
        self.assertEqual(measured["over_50_ms"]["intervals"], 1)

    def test_legacy_skew_does_not_move_complete_intervals_across_budgets(self):
        a, _ = self.qpc_inputs()
        header, first, *_ = a.read_text().splitlines()
        frame, _, origin, pid = map(int, first.split(","))
        elapsed_ms = 0
        rows = [header, first]
        for j, (reported_ms, actual_ms) in enumerate(((35, 31), (31, 35), (53, 49), (20, 20)), 1):
            elapsed_ms += actual_ms
            rows.append(f"{frame+j},{reported_ms},{origin+elapsed_ms*1_000_000},{pid}")
        a.write_text("\n".join(rows) + "\n")
        _, _, measured = ab.present_window(a, frame, elapsed_ms * 1_000_000)
        self.assertEqual(measured["intervals"], 4)
        self.assertEqual(measured["median_ms"], 33)
        self.assertEqual(measured["p95_ms"], 49)
        self.assertEqual(measured["p99_ms"], 49)
        self.assertEqual(measured["max_observed_present_gap_ms"], 49)
        self.assertEqual(measured["slower_than_30hz"], {
            "intervals": 2, "longest_run_intervals": 2, "longest_run_ms": 84,
        })
        self.assertEqual(measured["over_50_ms"]["intervals"], 0)
        self.assertEqual(measured["longest_observed_slow_streak_30hz_ms"], 84)

    def test_observed_slow_streak_clips_at_cutoff_without_changing_complete_stats(self):
        a, _ = self.qpc_inputs()
        header, first, *_ = a.read_text().splitlines()
        frame, _, stamp, pid = map(int, first.split(","))
        elapsed = 0
        rows = [header, first]
        for j, gap_ms in enumerate((20, 45, 50, 15, 40, 60, 500), 1):
            elapsed += gap_ms * 1_000_000
            rows.append(f"{frame+j},{gap_ms},{stamp+elapsed},{pid}")
        a.write_text("\n".join(rows) + "\n")
        for overlap, expected in ((0, 100), (33_333_333, 100),
                                  (33_333_334, 133.333334), (140_000_000, 240)):
            with self.subTest(overlap=overlap):
                _, _, metrics = ab.present_window(a, frame, 230_000_000 + overlap)
                self.assertEqual(metrics["intervals"], 6)
                self.assertEqual(metrics["max_complete_interval_ms"], 60)
                self.assertEqual(metrics["slower_than_30hz"]["longest_run_ms"], 100)
                self.assertAlmostEqual(metrics["longest_observed_slow_streak_30hz_ms"], expected)
                expected_excess = (45 + 50 + 40 + 60) - 4 * (1000 / 30)
                expected_excess += max(0, overlap * 30 - ab.NS) / 30e6
                self.assertAlmostEqual(metrics["observed_excess_over_30hz_ms"],
                                       expected_excess, places=12)

    def test_interval_starting_at_exact_cutoff_does_not_overlap(self):
        a, _ = self.qpc_inputs()
        _, _, frames = ab.present_window(a, 40, 4 * 16_000_000)
        self.assertEqual(frames["last_frame"], 44)
        self.assertEqual(frames["intervals"], 4)
        self.assertEqual(frames["max_observed_present_gap_ms"], 16)
        self.assertEqual(frames["observed_excess_over_30hz_ms"], 0)
        self.assertIsNone(frames["trailing_partial_interval"])

    def test_exact_cutoff_at_eof_counts_endpoint_and_its_texture_counters(self):
        a, _ = self.qpc_inputs()
        self.add_batch_columns(a, 32, 3)
        lines = a.read_text(encoding="utf-8").splitlines(keepends=True)
        a.write_text("".join(lines[:6]), encoding="utf-8")
        span = 4 * 16_000_000
        _, _, frames = ab.present_window(a, 40, span, texture_budget=32)
        self.assertEqual(frames["last_frame"], 44)
        self.assertEqual(frames["intervals"], 4)
        self.assertEqual(frames["texture_batch"]["counter_deltas"]["texture_batch_splits"], 12)
        self.assertIsNone(frames["trailing_partial_interval"])
        with self.assertRaisesRegex(ValueError, "end coverage"):
            ab.present_window(a, 40, span + 1, texture_budget=32)
        _, _, frames = ab.present_window(a, 40, span - 1, texture_budget=32)
        self.assertEqual(frames["intervals"], 3)
        self.assertEqual(frames["trailing_partial_interval"]["ending_frame"], 44)
        self.assertEqual(frames["texture_batch"]["counter_deltas"]["texture_batch_splits"], 9)

    def test_qpc_validates_and_summarizes_each_capture_once(self):
        a, b = self.qpc_inputs()
        with patch.object(ab, "capture_rows", wraps=ab.capture_rows) as capture:
            report = ab.compare_present(self.a, self.b, a, b, 40, 90, ab.NS, 3*Q)
        self.assertEqual([call.args[0] for call in capture.call_args_list], [self.a, self.b])
        self.assertEqual(report["baseline"]["start_s"], 0.25)
        self.assertEqual(report["candidate"]["start_s"], 0.75)
        # Keep validating the origin even after the selected resource window.
        rows = list(ab.capture_rows(self.b))
        rows[-1]["monotonic_ns"] += 1
        self.write(self.b, rows)
        with self.assertRaisesRegex(ValueError, "clocks disagree"):
            ab.compare_present(self.a, self.b, a, b, 40, 90, ab.NS, 3*Q)

    def test_qpc_rejects_wrong_process_clock_and_shifted_timestamp(self):
        a, b = self.qpc_inputs()
        rows = list(ab.capture_rows(self.b))
        original = rows[2].copy()
        for field, value, reason in (
            ("pid", 12, "different PID"), ("clock", "other", "no Windows QPC"),
            ("monotonic_ns", original["monotonic_ns"]+1, "clocks disagree"),
        ):
            with self.subTest(field=field):
                rows[2] = {**original, field: value}
                self.write(self.b, rows)
                with self.assertRaisesRegex(ValueError, reason):
                    ab.compare_present(self.a, self.b, a, b, 40, 90, ab.NS, 3*Q)

    def test_qpc_rejects_frame_gap_truncated_csv_and_duplicate_files(self):
        a, b = self.qpc_inputs()
        with self.assertRaisesRegex(ValueError, "independent present"):
            ab.compare_present(self.a, self.b, a, a, 40, 90, ab.NS, 3*Q)
        lines = a.read_text().splitlines(keepends=True)
        a.write_text("".join(lines[:5] + lines[6:]))
        with self.assertRaisesRegex(ValueError, "present gap"):
            ab.present_window(a, 40, ab.NS)
        late = lines[14].split(",")
        late[2] = str(int(late[2]) + 2 * ab.NS)
        a.write_text("".join(lines[:14]) + ",".join(late))
        with self.assertRaisesRegex(ValueError, "interval disagrees with Windows QPC"):
            ab.present_window(a, 40, ab.NS)
        a.write_text("".join(lines[:14]))
        with self.assertRaisesRegex(ValueError, "end coverage"):
            ab.present_window(a, 40, ab.NS)

    def add_batch_columns(self, path, budget, step):
        rows = path.read_text().splitlines()
        data = [rows[0] + ",texture_batch_mib," + ",".join(ab.TEXTURE_COUNTERS)]
        for i, line in enumerate(rows[1:]):
            splits, oversized = (100+i*step, 10+i) if budget else (0, 0)
            data.append(line + f",{budget},{splits},{oversized},50,{443+i*2}")
        path.write_text("\n".join(data) + "\n", encoding="utf-8")

    def test_texture_ab_reports_deltas_only_inside_the_frame_window(self):
        a, b = self.qpc_inputs()
        self.add_batch_columns(a, 0, 0)
        self.add_batch_columns(b, 32, 3)
        run = subprocess.run([sys.executable, SCRIPT, self.a, self.b,
                              "--baseline-present", a, "--candidate-present", b,
                              "--baseline-first-frame", "40", "--candidate-first-frame", "90",
                              "--duration", "1", "--texture-batch-ab"],
                             capture_output=True, text=True, check=True)
        r = json.loads(run.stdout)["present"]
        self.assertEqual(r["baseline"]["texture_batch"]["counter_deltas"]["texture_batch_splits"], 0)
        variant = r["candidate"]
        expected = 3 * variant["intervals"]
        self.assertEqual(variant["texture_batch"]["counter_deltas"]["texture_batch_splits"], expected)
        self.assertEqual(variant["texture_batch"]["counter_deltas"]["texture_deferred_skipped_draws"],
                         2 * variant["intervals"])

    def test_texture_ab_rejects_wrong_budget_missing_fields_and_counter_reset(self):
        a, b = self.qpc_inputs()
        with self.assertRaisesRegex(ValueError, "texture-batch telemetry"):
            ab.present_window(b, 90, ab.NS, texture_budget=32)
        self.add_batch_columns(a, 32, 3)
        with self.assertRaisesRegex(ValueError, "expected texture budget 0"):
            ab.present_window(a, 40, ab.NS, texture_budget=0)
        rows = a.read_text().splitlines()
        items = rows[3].split(",")
        items[-1] = "1"
        rows[3] = ",".join(items)
        a.write_text("\n".join(rows) + "\n")
        with self.assertRaisesRegex(ValueError, "negative or restarted"):
            ab.present_window(a, 40, ab.NS, texture_budget=32)

    def test_texture_ab_validates_disabled_and_closing_markers(self):
        a, b = self.qpc_inputs()
        span = 4 * 16_000_000 - 1
        self.add_batch_columns(a, 0, 0)
        lines = a.read_text().splitlines()
        for index in (-4, -3):
            with self.subTest(counter=index):
                modified = lines.copy()
                for line_index in range(1, len(modified)):
                    row = modified[line_index].split(",")
                    row[index] = "1"
                    modified[line_index] = ",".join(row)
                a.write_text("\n".join(modified) + "\n")
                with self.assertRaisesRegex(ValueError, "must be zero"):
                    ab.present_window(a, 40, span, texture_budget=0)

        self.add_batch_columns(b, 32, 3)
        span = 4 * 22_000_000 - 1
        lines = b.read_text().splitlines()
        for index, value, reason in ((-5, "0", "expected texture budget"),
                                     (-4, "0", "negative or restarted")):
            with self.subTest(reason=reason):
                modified = lines.copy()
                row = modified[5].split(",")
                row[index] = value
                modified[5] = ",".join(row)
                b.write_text("\n".join(modified) + "\n")
                with self.assertRaisesRegex(ValueError, reason):
                    ab.present_window(b, 90, span, texture_budget=32)

    def test_present_reports_upload_ring_peak_inside_window_and_marks_legacy(self):
        a, b = self.qpc_inputs()
        span = 4 * 16_000_000 - 1
        args = (self.a, self.b, a, b, 40, 90, ab.NS, 3 * Q)
        legacy = ab.compare_present(*args)["present"]
        self.assertIsNone(legacy["baseline"]["upload_ring"])
        self.assertFalse(legacy["upload_ring_checked_in_both_runs"])
        for path in (a, b):
            lines = path.read_text().splitlines()
            path.write_text(lines[0] + ",ring_used_bytes,ring_capacity_bytes,ring_overflows\n" +
                            "".join(f"{line},{i},200,0\n" for i, line in enumerate(lines[1:])))
        _, _, window = ab.present_window(a, 40, span)
        self.assertEqual(window["upload_ring"], {"capacity_bytes": 200, "sampled_peak_used_bytes": 3})
        self.assertTrue(ab.compare_present(*args)["present"]["upload_ring_checked_in_both_runs"])

    def test_present_rejects_untrustworthy_upload_ring_evidence(self):
        a, _ = self.qpc_inputs()
        lines = a.read_text().splitlines()
        span = 4 * 16_000_000 - 1
        header = ",ring_used_bytes,ring_capacity_bytes,ring_overflows"
        cases = ((0, ",1,8,1", "upload-ring overflow"),
                 (2, ",1,8,1", "upload-ring overflow"),
                 (4, ",1,8,1", "upload-ring overflow"),
                 (4, ",1,9,0", "capacity changed"),
                 (1, ",9,8,0", "invalid upload-ring counters"),
                 (1, ",1,8,", "missing or invalid upload-ring counters"))
        for index, value, error in cases:
            with self.subTest(index=index, value=value):
                a.write_text(lines[0] + header + "\n" + "".join(
                    line + (value if i == index else ",1,8,0") + "\n"
                    for i, line in enumerate(lines[1:])))
                with self.assertRaisesRegex(ValueError, error):
                    ab.present_window(a, 40, span)
        a.write_text(lines[0] + ",ring_overflows\n" + "".join(f"{line},0\n" for line in lines[1:]))
        with self.assertRaisesRegex(ValueError, "incomplete upload-ring telemetry"):
            ab.present_window(a, 40, span)

    def test_slow_streaks_measure_count_and_wall_time_separately(self):
        times = [33.0, 35, 70, 20, 50, 55, 110, 30, 33.333333, 33.333334]
        self.assertEqual(ab.slow_intervals(times, 1000/30),
                         {"intervals": 6, "longest_run_intervals": 3, "longest_run_ms": 215})
        self.assertEqual(ab.slow_intervals(times, 50),
                         {"intervals": 3, "longest_run_intervals": 2, "longest_run_ms": 165})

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
        rows[0]["elapsed_ns"] = 5_000_000
        rows[0]["working_set_bytes"] = rows[-1]["working_set_bytes"] = 9 * 2**30
        self.write(self.a, rows)
        r = ab.summarize(self.a, 1, ab.NS - 1, 3 * Q)
        self.assertEqual(r["samples"], 3)
        self.assertEqual(r["sampled_peak_working_set_bytes"], 128 * MIB)
        self.assertEqual(r["median_read_cpu_ms"], 5)

    def test_sampler_complete_cost_exposes_cpu_bursts_with_same_median(self):
        for path, burst in ((self.a, False), (self.b, True)):
            rows = self.make(range(0, ab.NS + 1, Q), read=10_000_000)
            rows[0]["elapsed_ns"] = 5_000_000
            # A high CPU cost outside the complete-read window cannot skew it.
            rows[0]["read_cpu_ns"] = rows[-1]["read_cpu_ns"] = 10_000_000
            if burst:
                rows[2].update(read_wall_ns=40_000_000, read_cpu_ns=20_000_000)
            self.write(path, rows)
        span = ab.NS - 1
        report = ab.compare(self.a, self.b, 1, 1, span, 3 * Q)
        a, b = report["baseline"], report["candidate"]
        self.assertEqual(a["median_read_cpu_ms"], b["median_read_cpu_ms"])
        self.assertEqual(a["sampler_complete_read_cost"], {
            "wall_total_ms": 30, "cpu_total_ms": 15, "cpu_p95_ms": 5,
            "cpu_mean_cores_over_window": 15_000_000 / span,
        })
        self.assertEqual(b["sampler_complete_read_cost"], {
            "wall_total_ms": 60, "cpu_total_ms": 30, "cpu_p95_ms": 20,
            "cpu_mean_cores_over_window": 30_000_000 / span,
        })
        self.assertEqual(b["boundary_read_overhead"]["samples"], 2)

    def test_boundary_overhead_excludes_reads_that_only_touch_window(self):
        rows = self.make([9, 20, 50, 80, 101], read=2)
        self.write(self.a, rows)
        report = ab.summarize(self.a, 10, 90, 40)
        self.assertEqual(report["samples"], 3)
        self.assertEqual(report["boundary_read_overhead"],
                         {"samples": 0, "overlap_ms": 0, "max_overlap_ms": 0})

    def test_floored_midpoint_keeps_exact_odd_read_at_start(self):
        rows = self.make([1, 100, 199])
        rows[0].update(read_wall_ns=3, working_set_bytes=999 * MIB)
        rows[-1].update(read_wall_ns=3, working_set_bytes=1000 * MIB)
        self.write(self.a, rows)
        report = ab.summarize(self.a, 0, 201, 100)
        self.assertEqual(report["samples"], 3)
        self.assertEqual(report["sampled_peak_working_set_bytes"], 1000 * MIB)
        with self.assertRaisesRegex(ValueError, "fewer than three samples"):
            ab.summarize(self.a, 0, 200, 100)

    def test_reject_read_before_origin_and_overlap_in_both_modes(self):
        a, b = self.qpc_inputs()
        valid = list(ab.capture_rows(self.b))
        for index, width, reason in (
            (0, 4_000_002, "before capture origin"),
            (2, 496_000_001, "overlapping resource read intervals"),
        ):
            broken = [dict(row) for row in valid]
            broken[index]["read_wall_ns"] = width
            self.write(self.b, broken)
            with self.subTest(reason=reason):
                with self.assertRaisesRegex(ValueError, reason):
                    ab.compare(self.a, self.b, Q, 3 * Q, ab.NS, Q)
                with self.assertRaisesRegex(ValueError, reason):
                    ab.compare_present(self.a, self.b, a, b, 40, 90, ab.NS, Q)
        # A read ending exactly when the next read starts does not overlap.
        valid[2]["read_wall_ns"] = 496_000_000
        self.write(self.b, valid)
        self.assertEqual(len(list(ab.capture_rows(self.b))), len(valid))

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

    def test_configured_cadence_rejects_different_intervals_with_equal_observed_gaps(self):
        a, b = self.qpc_inputs()
        candidate = list(ab.capture_rows(self.b))
        baseline = list(ab.capture_rows(self.a))
        def save(rows, path, interval):
            self.write(path, [dict(row, sampler_interval_ns=interval) for row in rows])
        save(baseline, self.a, Q)
        save(candidate, self.b, Q // 2)  # same observed gaps after missing every other slot
        calls = (
            lambda: ab.compare(self.a, self.b, Q, 3*Q, ab.NS, Q),
            lambda: ab.compare_present(self.a, self.b, a, b, 40, 90, ab.NS, Q),
        )
        for compare in calls:
            with self.assertRaisesRegex(ValueError, "requested capture intervals differ"):
                compare()
        save(candidate, self.b, Q)
        result = calls[1]()
        self.assertEqual([result[k]["requested_interval_ns"] for k in ("baseline", "candidate")], [Q, Q])
        self.write(self.b, candidate)  # historical captures have unknown requested cadence
        self.assertEqual(result["baseline"]["sampling_grid"], dict(empty_slots=0, longest_empty_run=0))
        legacy = calls[1]()["candidate"]
        self.assertIsNone(legacy["requested_interval_ns"])
        self.assertIsNone(legacy["sampling_grid"])

    def test_sampling_grid_distinguishes_gaps_with_the_same_median(self):
        for path, slots in ((self.a, range(9)), (self.b, (0, 1, 2, 5, 6, 7, 8))):
            # Both complete captures span the same interval; A/B medians match.
            rows = self.make((i * Q + 2 for i in slots), read=5)
            self.write(path, [dict(row, sampler_interval_ns=Q) for row in rows])
        report = ab.compare(self.a, self.b, 0, 0, 9 * Q, 3 * Q)
        a, b = report["baseline"], report["candidate"]
        self.assertEqual(a["median_interval_s"], b["median_interval_s"])
        self.assertEqual(b["sampling_grid"], dict(empty_slots=2, longest_empty_run=2))
        self.assertEqual(a["sampling_grid"], dict(empty_slots=0, longest_empty_run=0))

    def test_sampling_grid_uses_complete_read_starts_not_midpoints(self):
        # The first read straddles a slot boundary but belongs to slot zero.
        rows = self.make((Q + 3, 2 * Q + 29, 3 * Q + 29, 5 * Q), read=26)
        self.write(self.a, [dict(row, sampler_interval_ns=Q) for row in rows])
        summary = ab.summarize(self.a, Q - 10, 4 * Q + 10, 2 * Q)
        self.assertEqual(summary["samples"], 3)
        self.assertEqual(summary["sampling_grid"], dict(empty_slots=1, longest_empty_run=1))

    def test_interval_metadata_validates_entire_capture(self):
        a, b = self.qpc_inputs()
        rows = [dict(row, sampler_interval_ns=Q) for row in ab.capture_rows(self.b)]
        for value, error in (
            (None, "invalid"), (True, "invalid"), (0, "invalid"),
            (60 * ab.NS + 1, "invalid"), (Q + 1, "changes"),
        ):
            with self.subTest(value=value):
                self.write(self.b, rows[:-1] + [dict(rows[-1], sampler_interval_ns=value)])
                with self.assertRaisesRegex(ValueError, error):
                    ab.compare_present(self.a, self.b, a, b, 40, 90, ab.NS, Q)
        rows[-1].pop("sampler_interval_ns")
        self.write(self.b, rows)
        with self.assertRaisesRegex(ValueError, "missing mid-capture"):
            ab.compare_present(self.a, self.b, a, b, 40, 90, ab.NS, Q)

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
