#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare matched Windows resource windows, optionally anchored to present frames."""

import argparse
from bisect import bisect_right
import csv
import json
import math
from pathlib import Path
from statistics import median
import sys

NS = 1_000_000_000
PRESENT_CLOCK_SKEW_MS = 5
KEYS = ("elapsed_ns", "working_set_bytes", "private_commit_bytes",
        "cpu_kernel_ns", "cpu_user_ns", "page_faults_total", "read_wall_ns", "read_cpu_ns")
METRICS = ("median_working_set_bytes", "sampled_peak_working_set_bytes",
           "median_private_commit_bytes", "sampled_peak_private_commit_bytes",
           "mean_cpu_cores", "page_faults_per_second")


def process_identity(row):
    """Legacy captures can omit identity, but reported fields must be valid."""
    pid = row.get("pid")
    birth = row.get("process_created_filetime_ns")
    if "pid" in row and (type(pid) is not int or not 0 < pid <= 0xffffffff):
        raise ValueError("invalid resource PID")
    if "process_created_filetime_ns" in row and (
        type(birth) is not int or not 0 < birth < 100 * 2**64 or birth % 100
    ):
        raise ValueError("invalid process creation time")
    return pid, birth


def unique_resource_fields(fields):
    row = {}
    for name, value in fields:
        if name in row:
            raise ValueError(f"duplicate resource field: {name}")
        row[name] = value
    return row


def sample_bounds(row):
    """Reconstruct the Windows sampler's interval from its floored midpoint."""
    midpoint = row["elapsed_ns"]
    wall = row["read_wall_ns"]
    return midpoint - wall // 2, midpoint + (wall + 1) // 2


def capture_rows(path):
    previous = previous_identity = previous_interval = prior_end = None
    with path.open(encoding="utf-8") as file:
        for i, line in enumerate(file, 1):
            try:
                row = json.loads(line, object_pairs_hook=unique_resource_fields)
                if not isinstance(row, dict) or row.get("schema") != "windows-process-resources-v1":
                    raise ValueError("expected Windows process-resource schema")
                if any(type(row.get(k)) is not int or row[k] < 0 for k in KEYS):
                    raise ValueError("missing or invalid resource counters")
                if row["page_faults_total"] >= 2**32:
                    raise ValueError("invalid 32-bit page-fault counter")
                interval = row.get("sampler_interval_ns")
                if "sampler_interval_ns" in row and (type(interval) is not int or not 0 < interval <= 60 * NS):
                    raise ValueError("invalid requested sampler interval")
                if previous is not None and previous_interval != interval:
                    raise ValueError("requested sampler interval changes or is missing mid-capture")
                identity = process_identity(row)
                if previous is not None and identity != previous_identity:
                    raise ValueError("different PID or process creation time; identity changes or is missing mid-capture")
                if previous is not None and (
                    row["elapsed_ns"] <= previous["elapsed_ns"] or
                    any(row[k] < previous[k] for k in ("cpu_user_ns", "cpu_kernel_ns"))
                ):
                    raise ValueError("elapsed time or CPU counters restarted")
                begin, end = sample_bounds(row)
                if begin < 0:
                    raise ValueError("resource read begins before capture origin")
                if prior_end is not None and begin < prior_end:
                    raise ValueError("overlapping resource read intervals")
                prior_end = end
            except ValueError as exc:
                raise ValueError(f"{path.name}:{i}: {exc}") from exc
            previous, previous_identity, previous_interval = row, identity, interval
            yield row


TEXTURE_COUNTERS = ("texture_batch_splits", "texture_batch_oversized",
                    "texture_prefetch_deferred_bursts", "texture_deferred_skipped_draws")


def slow_intervals(times, threshold):
    count = run = longest = 0
    total_ms = longest_ms = 0.0
    for value in times:
        if value > threshold:
            count += 1
            run += 1
            total_ms += value
            longest = max(longest, run)
            longest_ms = max(longest_ms, total_ms)
        else:
            run = 0
            total_ms = 0.0
    return {"intervals": count, "longest_run_intervals": longest,
            "longest_run_ms": round(longest_ms, 6)}


def texture_counters(path, row, budget, previous):
    try:
        actual = int(row["texture_batch_mib"])
        values = tuple(int(row[key]) for key in TEXTURE_COUNTERS)
    except (KeyError, ValueError, TypeError) as exc:
        raise ValueError(f"{path.name}: missing or invalid texture-batch telemetry") from exc
    if actual != budget:
        raise ValueError(f"{path.name}: expected texture budget {budget} MiB, got {actual}")
    if any(v < 0 for v in values) or (previous is not None and any(a > b for a, b in zip(previous, values))):
        raise ValueError(f"{path.name}: texture counters are negative or restarted")
    if budget == 0 and any(values[:2]):
        raise ValueError(f"{path.name}: batch splits and oversized requests must be zero with budget off")
    return values


UPLOAD_RING = ("ring_used_bytes", "ring_capacity_bytes", "ring_overflows")


def upload_ring(path, row, prior_capacity):
    try:
        used, capacity, overflows = (int(row[key]) for key in UPLOAD_RING)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{path.name}: missing or invalid upload-ring counters") from exc
    if capacity <= 0 or not 0 <= used <= capacity or overflows < 0:
        raise ValueError(f"{path.name}: invalid upload-ring counters")
    if prior_capacity is not None and capacity != prior_capacity:
        raise ValueError(f"{path.name}: upload-ring capacity changed during the guarded window")
    if overflows:
        raise ValueError(f"{path.name}: upload-ring overflow at or before a window marker; "
                         "visual fidelity is not established")
    return used, capacity


def present_window(path, first_frame, span, *, texture_budget=None, completions=None):
    """Use intervals with both endpoints inside the QPC window."""
    with path.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file)
        fieldnames = reader.fieldnames or ()
        columns = set(fieldnames)
        if len(columns) != len(fieldnames) or "" in columns:
            raise ValueError(f"{path.name}: duplicate or empty present column")
        if not {"frame", "interval_ms", "monotonic_ns", "pid"} <= columns:
            raise ValueError(f"{path.name}: incompatible present CSV")
        tracks_ring = bool(columns.intersection(UPLOAD_RING))
        if tracks_ring and not set(UPLOAD_RING) <= columns:
            raise ValueError(f"{path.name}: incomplete upload-ring telemetry")
        ring_capacity = None
        peak_ring_used = 0
        start = prior = pid = None
        times = []
        max_observed_gap_ns = observed_slow_run_ns = longest_observed_slow_run_ns = 0
        excess_30hz_scaled_ns = 0
        first_counts = counts = None
        for r in reader:
            if None in r or None in r.values():
                raise ValueError(f"{path.name}: wrong number of fields in present row {reader.line_num}")
            try:
                frame, stamp, current_pid = (int(r[k]) for k in ("frame", "monotonic_ns", "pid"))
                dt = float(r["interval_ms"])
            except (ValueError, TypeError) as exc:
                raise ValueError(f"{path.name}: malformed present row") from exc
            if frame < first_frame and start is None:
                continue
            if stamp <= 0 or not 0 < current_pid <= 0xffffffff or not math.isfinite(dt) or dt <= 0:
                raise ValueError(f"{path.name}: missing or invalid present timestamp, PID or interval")
            if start is None:
                if frame != first_frame:
                    break
                start, pid = stamp, current_pid
                if tracks_ring:
                    peak_ring_used, ring_capacity = upload_ring(path, r, None)
                if texture_budget is not None:
                    first_counts = counts = texture_counters(path, r, texture_budget, None)
            else:
                if frame != prior[0] + 1 or stamp <= prior[1] or current_pid != pid:
                    raise ValueError(f"{path.name}: present gap, restart or PID mismatch")
                end = start + span
                if tracks_ring:
                    # Guard the trailing interval, but don't use a sample beyond
                    # the cutoff for the measured peak inside the window.
                    used, _ = upload_ring(path, r, ring_capacity)
                    if stamp <= end:
                        peak_ring_used = max(peak_ring_used, used)
                qpc_interval_ms = (stamp - prior[1]) / 1e6
                if prior[1] < end:
                    # Legacy captures read the interval and stamp separately.
                    # Validate the reported interval, then use endpoints on the
                    # same clock as the comparison window for all pacing stats.
                    if abs(qpc_interval_ms - dt) > PRESENT_CLOCK_SKEW_MS:
                        raise ValueError(f"{path.name}: present interval disagrees with Windows QPC "
                                         f"at frame {frame}")
                    observed_ns = min(stamp, end) - prior[1]
                    max_observed_gap_ns = max(max_observed_gap_ns, observed_ns)
                    # Compare integer QPC nanoseconds to the exact 1/30 s budget.
                    # A short trailing overlap alone is not evidence of a slow frame.
                    excess_scaled_ns = observed_ns * 30 - NS
                    if excess_scaled_ns > 0:
                        excess_30hz_scaled_ns += excess_scaled_ns
                        observed_slow_run_ns += observed_ns
                        longest_observed_slow_run_ns = max(longest_observed_slow_run_ns,
                                                           observed_slow_run_ns)
                    else:
                        observed_slow_run_ns = 0
                if texture_budget is not None:
                    # Verify the first marker beyond the cutoff too: it is
                    # evidence for the trailing stall, but not a counter sample.
                    next_counts = texture_counters(path, r, texture_budget, counts)
                    if stamp <= end:
                        counts = next_counts
                if stamp <= end:
                    if completions is not None:
                        completions.append(stamp)
                    times.append(qpc_interval_ms)
                if stamp >= end:
                    overlap_ns = end - prior[1] if stamp > end else 0
                    last_frame = prior[0] if stamp > end else frame
                    if len(times) < 3:
                        raise ValueError(f"{path.name}: fewer than three complete present intervals")
                    ordered = sorted(times)
                    result = {
                        "first_frame": first_frame, "last_frame": last_frame, "intervals": len(times),
                        "median_ms": median(times),
                        "upload_ring": {"capacity_bytes": ring_capacity, "sampled_peak_used_bytes": peak_ring_used}
                        if tracks_ring else None,
                        "max_complete_interval_ms": ordered[-1],
                        # QPC time without a completion, clipped to the comparison window.
                        "max_observed_present_gap_ms": max_observed_gap_ns / 1e6,
                        "longest_observed_slow_streak_30hz_ms": longest_observed_slow_run_ns / 1e6,
                        "observed_excess_over_30hz_ms": excess_30hz_scaled_ns / 30e6,
                        # Do not dilute matched statistics with a frame that extends past the endpoint.
                        # Its overlap can still be a stall seen by the player before the endpoint.
                        "trailing_partial_interval": {
                            "ending_frame": frame,
                            "recorded_interval_ms": dt,
                            "inside_window_ms": overlap_ns / 1e6,
                        } if overlap_ns else None,
                        "p95_ms": ordered[(95 * len(times) + 99) // 100 - 1],
                        "p99_ms": ordered[(99 * len(times) + 99) // 100 - 1],
                        "slower_than_30hz": slow_intervals(times, 1000 / 30),
                        "over_50_ms": slow_intervals(times, 50),
                    }
                    if texture_budget is not None:
                        result["texture_batch"] = {
                            "budget_mib": texture_budget,
                            "counter_deltas": {key: b - a for key, a, b in
                                               zip(TEXTURE_COUNTERS, first_counts, counts)},
                        }
                    return pid, start, result
            prior = frame, stamp
    raise ValueError(f"{path.name}: selected start frame or end coverage is missing")


def compare_present(baseline, candidate, present_a, present_b, first_a, first_b, span, gap,
                    *, texture_batch_ab=False, max_sampler_p95_ms=None):
    if present_a.samefile(present_b):
        raise ValueError("baseline and candidate must be independent present files")
    completions_a, completions_b = [], []
    pid_a, stamp_a, frames_a = present_window(
        present_a, first_a, span, texture_budget=0 if texture_batch_ab else None, completions=completions_a)
    pid_b, stamp_b, frames_b = present_window(
        present_b, first_b, span, texture_budget=32 if texture_batch_ab else None, completions=completions_b)
    result, (origin_a, origin_b), have_lifetimes = compare_windows(
        baseline, candidate, None, None, span, gap,
        anchors=((pid_a, stamp_a), (pid_b, stamp_b)), max_sampler_p95_ms=max_sampler_p95_ms)
    for label, origin, completions in (("baseline", origin_a, completions_a),
                                        ("candidate", origin_b, completions_b)):
        usage = result[label]
        begin, end = usage["cpu_sampled_elapsed_range_ns"]
        # Align using integer QPC nanoseconds, not rounded seconds or average FPS.
        count = bisect_right(completions, origin + end) - bisect_right(completions, origin + begin)
        usage["engine_cpu_per_present"] = {
            "completed_intervals": count,
            "sampled_window_share": (end - begin) / span,
            "cpu_ms_per_completion": usage["cpu_sampled_ns"] / (1e6 * count) if count else None,
        }
    result["present"] = {
        "baseline": frames_a, "candidate": frames_b,
        "process_lifetimes_checked": have_lifetimes,
        "upload_ring_checked_in_both_runs": all(f["upload_ring"] is not None for f in (frames_a, frames_b)),
        "delta_candidate_minus_baseline_ms": {
            key: round(frames_b[key] - frames_a[key], 6)
            for key in ("median_ms", "p95_ms", "p99_ms",
                        "longest_observed_slow_streak_30hz_ms", "observed_excess_over_30hz_ms")
        },
        "note": ("Native queue-present returns, not display scanout. Boundary intervals are separate "
                 "from matched statistics. QPC gap and slow-streak metrics count only in-window time. "
                 "They do not identify the cause of a stall. CPU per completion uses only the resource sample span; "
                 "it is not per-frame instrumentation. Verify the same race marker in both runs."),
    }
    return result


def summarize(path, start, span, max_gap, *, include_identity=False, anchor=None):
    origin = None
    stop = start + span if anchor is None else None
    # Validate the clock and select samples from the same read of the capture.
    # Keep only samples whose entire resource read lies within the window.
    rows = []
    boundary_count = boundary_wall = boundary_peak = 0
    previous_slot = None
    empty_slots = longest_empty_run = 0
    for row in capture_rows(path):
        if anchor is not None:
            pid, first_present = anchor
            stamp = row.get("monotonic_ns")
            if (row.get("clock") != "windows-qpc" or row.get("pid") != pid
                    or type(stamp) is not int or stamp <= 0):
                raise ValueError(f"{path.name}: resource trace has a different PID or no Windows QPC stamp")
            row_origin = stamp - row["elapsed_ns"]
            if row_origin <= 0 or (origin is not None and origin != row_origin):
                raise ValueError(f"{path.name}: resource QPC and elapsed clocks disagree")
            if origin is None:
                origin = row_origin
                start = first_present - origin
                if start < 0:
                    raise ValueError("start the resource sampler before the selected first frame")
                stop = start + span
        begin, end = sample_bounds(row)
        if start <= begin and end <= stop:
            rows.append(row)
            if (interval := row.get("sampler_interval_ns")) is not None:
                # The midpoint can lie in a later slot than the actual read start.
                slot = begin // interval
                if previous_slot is not None:
                    missed = max(0, slot - previous_slot - 1)
                    empty_slots += missed
                    longest_empty_run = max(longest_empty_run, missed)
                previous_slot = slot
        else:
            overlap = min(stop, end) - max(start, begin)
            if overlap > 0:
                boundary_count += 1
                boundary_wall += overlap
                boundary_peak = max(boundary_peak, overlap)
    if anchor is not None and origin is None:
        raise ValueError(f"{path.name}: empty resource capture")
    if len(rows) < 3:
        raise ValueError(f"{path.name}: matched window has fewer than three samples")
    ticks = [r["elapsed_ns"] for r in rows]
    gaps = [b - a for a, b in zip(ticks, ticks[1:])]
    maximum = max(max(gaps), ticks[0] - start, stop - ticks[-1])
    if maximum > max_gap or 2 * (ticks[-1] - ticks[0]) < span:
        raise ValueError(f"{path.name}: insufficient coverage of the matched window")
    first, last = rows[0], rows[-1]
    dt = ticks[-1] - ticks[0]
    cpu = sum(last[k] - first[k] for k in ("cpu_user_ns", "cpu_kernel_ns"))
    faults = [r["page_faults_total"] for r in rows]
    wrapped = any(b < a for a, b in zip(faults, faults[1:]))
    read_wall = sorted(r["read_wall_ns"] for r in rows)
    read_cpu = sorted(r["read_cpu_ns"] for r in rows)
    rank95 = (95 * len(rows) + 99) // 100 - 1
    p95 = read_wall[rank95]
    total_read_cpu = sum(read_cpu)
    stats = {
        "start_s": start / NS, "end_s": stop / NS,
        "samples": len(rows), "observed_span_s": dt / NS,
        "requested_interval_ns": first.get("sampler_interval_ns"),
        "sampling_grid": None if previous_slot is None else {
            "empty_slots": empty_slots, "longest_empty_run": longest_empty_run,
        },
        "median_interval_s": median(gaps) / NS, "max_coverage_gap_s": maximum / NS,
        "median_read_wall_ms": median(read_wall) / 1e6,
        "p95_read_wall_ms": p95 / 1e6,
        "median_read_cpu_ms": median(read_cpu) / 1e6,
        "sampler_complete_read_cost": {
            "wall_total_ms": sum(read_wall) / 1e6,
            "cpu_total_ms": total_read_cpu / 1e6,
            "cpu_p95_ms": read_cpu[rank95] / 1e6,
            "cpu_mean_cores_over_window": total_read_cpu / span,
        },
        "boundary_read_overhead": {
            "samples": boundary_count,
            "overlap_ms": boundary_wall / 1e6,
            "max_overlap_ms": boundary_peak / 1e6,
        },
        "cpu_sampled_elapsed_range_ns": [ticks[0], ticks[-1]],
        "cpu_sampled_ns": cpu,
        "mean_cpu_cores": round(cpu / dt, 6),
        "page_faults_per_second": None if wrapped else round((faults[-1] - faults[0]) * NS / dt, 6),
    }
    for key in ("working_set_bytes", "private_commit_bytes"):
        values = [r[key] for r in rows]
        stats["median_" + key] = median(values)
        stats["sampled_peak_" + key] = max(values)
    if include_identity:
        stats["_identity"] = process_identity(first)
        stats["_clock_origin_ns"] = origin
    return stats


def compare(baseline, candidate, start_a, start_b, span, gap, *, max_sampler_p95_ms=None):
    result, _, _ = compare_windows(baseline, candidate, start_a, start_b, span, gap,
                                   max_sampler_p95_ms=max_sampler_p95_ms)
    return result


def compare_windows(baseline, candidate, start_a, start_b, span, gap, *,
                    anchors=(None, None), max_sampler_p95_ms=None):
    if max_sampler_p95_ms is not None and (
        not math.isfinite(max_sampler_p95_ms) or max_sampler_p95_ms <= 0
    ):
        raise ValueError("maximum sampler p95 must be positive and finite")
    if baseline.samefile(candidate):
        raise ValueError("baseline and candidate must be independent capture files")
    a = summarize(baseline, start_a, span, gap, include_identity=True, anchor=anchors[0])
    b = summarize(candidate, start_b, span, gap, include_identity=True, anchor=anchors[1])
    origins = a.pop("_clock_origin_ns"), b.pop("_clock_origin_ns")
    identity_a, identity_b = a.pop("_identity"), b.pop("_identity")
    have_lifetimes = None not in identity_a and None not in identity_b
    if have_lifetimes and identity_a == identity_b:
        raise ValueError("baseline and candidate reuse the same process lifetime; relaunch the engine")
    if max_sampler_p95_ms is not None:
        for label, stats in (("baseline", a), ("candidate", b)):
            p95 = stats["p95_read_wall_ms"]
            if p95 > max_sampler_p95_ms:
                raise ValueError(f"{label} sampler p95 {p95:g} ms exceeds {max_sampler_p95_ms:g} ms")
    interval_a, interval_b = a["requested_interval_ns"], b["requested_interval_ns"]
    if interval_a is not None and interval_b is not None and interval_a != interval_b:
        raise ValueError("requested capture intervals differ; use the same --interval")
    lo, hi = sorted((a["median_interval_s"], b["median_interval_s"]))
    if hi > 1.25 * lo:
        raise ValueError("capture cadences differ by more than 25%; use comparable sampling")
    return {"schema": "windows-resource-pair-v1", "baseline": a, "candidate": b,
            "delta_candidate_minus_baseline": {
                k: None if a[k] is None or b[k] is None else round(b[k] - a[k], 6)
                for k in METRICS
            }}, origins, have_lifetimes


def seconds(value):
    try:
        t = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected seconds") from exc
    if not math.isfinite(t) or not 0 <= t <= 3600:
        raise argparse.ArgumentTypeError("expected seconds between 0 and 3600")
    return round(t * NS)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("baseline", type=Path)
    p.add_argument("candidate", type=Path)
    p.add_argument("--baseline-start", type=seconds)
    p.add_argument("--candidate-start", type=seconds)
    p.add_argument("--duration", type=seconds, required=True)
    p.add_argument("--max-gap", type=seconds, default=750_000_000)
    p.add_argument("--max-sampler-p95-ms", type=float,
                   help="reject a pair if either run's in-window resource reads exceed this p95 wall cost")
    p.add_argument("--baseline-present", type=Path)
    p.add_argument("--candidate-present", type=Path)
    p.add_argument("--baseline-first-frame", type=int)
    p.add_argument("--candidate-first-frame", type=int)
    p.add_argument("--texture-batch-ab", action="store_true",
                   help="require 0/32 MiB texture budgets in the paired present CSVs")
    args = p.parse_args()
    if not args.duration or not args.max_gap:
        p.error("--duration and --max-gap must be positive")
    timing = (args.baseline_start, args.candidate_start)
    frames = (args.baseline_present, args.candidate_present,
              args.baseline_first_frame, args.candidate_first_frame)
    by_frame = any(v is not None for v in frames)
    if args.texture_batch_ab and not by_frame:
        p.error("--texture-batch-ab requires present CSVs")
    if by_frame:
        if (any(v is None for v in frames) or any(v is not None for v in timing)
                or min(frames[2:]) < 0):
            p.error("provide both present CSVs and nonnegative first frames instead of elapsed starts")
    elif any(v is None for v in timing):
        p.error("provide both elapsed starts or both present CSVs and first frames")
    try:
        if by_frame:
            result = compare_present(args.baseline, args.candidate, *frames, args.duration, args.max_gap,
                                     texture_batch_ab=args.texture_batch_ab,
                                     max_sampler_p95_ms=args.max_sampler_p95_ms)
        else:
            result = compare(args.baseline, args.candidate, *timing, args.duration, args.max_gap,
                             max_sampler_p95_ms=args.max_sampler_p95_ms)
    except (OSError, ValueError) as exc:
        print(f"Comparison refused: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
