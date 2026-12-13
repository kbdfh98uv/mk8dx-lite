#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare manually matched Windows process-resource capture windows."""

import argparse
import json
import math
from pathlib import Path
from statistics import median
import sys

NS = 1_000_000_000
KEYS = ("elapsed_ns", "working_set_bytes", "private_commit_bytes",
        "cpu_kernel_ns", "cpu_user_ns", "page_faults_total", "read_wall_ns", "read_cpu_ns")
METRICS = ("median_working_set_bytes", "sampled_peak_working_set_bytes",
           "median_private_commit_bytes", "sampled_peak_private_commit_bytes",
           "mean_cpu_cores", "page_faults_per_second")


def capture_rows(path):
    previous = None
    with path.open(encoding="utf-8") as file:
        for i, line in enumerate(file, 1):
            try:
                row = json.loads(line)
                if not isinstance(row, dict) or row.get("schema") != "windows-process-resources-v1":
                    raise ValueError("expected Windows process-resource schema")
                if any(type(row.get(k)) is not int or row[k] < 0 for k in KEYS):
                    raise ValueError("missing or invalid resource counters")
                if row["page_faults_total"] >= 2**32:
                    raise ValueError("invalid 32-bit page-fault counter")
                if previous is not None and (
                    row["elapsed_ns"] <= previous["elapsed_ns"] or
                    any(row[k] < previous[k] for k in ("cpu_user_ns", "cpu_kernel_ns"))
                ):
                    raise ValueError("elapsed time or CPU counters restarted")
            except ValueError as exc:
                raise ValueError(f"{path.name}:{i}: {exc}") from exc
            previous = row
            yield row


def summarize(path, start, span, max_gap):
    stop = start + span
    # Use only samples whose entire read lies within the chosen window.
    rows = [r for r in capture_rows(path)
            if 2 * (r["elapsed_ns"] - start) >= r["read_wall_ns"]
            and 2 * (stop - r["elapsed_ns"]) >= r["read_wall_ns"]]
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
    stats = {
        "start_s": start / NS, "end_s": stop / NS,
        "samples": len(rows), "observed_span_s": dt / NS,
        "median_interval_s": median(gaps) / NS, "max_coverage_gap_s": maximum / NS,
        "median_read_wall_ms": median(r["read_wall_ns"] for r in rows) / 1e6,
        "median_read_cpu_ms": median(r["read_cpu_ns"] for r in rows) / 1e6,
        "mean_cpu_cores": round(cpu / dt, 6),
        "page_faults_per_second": None if wrapped else round((faults[-1] - faults[0]) * NS / dt, 6),
    }
    for key in ("working_set_bytes", "private_commit_bytes"):
        values = [r[key] for r in rows]
        stats["median_" + key] = median(values)
        stats["sampled_peak_" + key] = max(values)
    return stats


def compare(baseline, candidate, start_a, start_b, span, gap):
    if baseline.samefile(candidate):
        raise ValueError("baseline and candidate must be independent capture files")
    a = summarize(baseline, start_a, span, gap)
    b = summarize(candidate, start_b, span, gap)
    lo, hi = sorted((a["median_interval_s"], b["median_interval_s"]))
    if hi > 1.25 * lo:
        raise ValueError("capture cadences differ by more than 25%; use comparable sampling")
    return {"schema": "windows-resource-pair-v1", "baseline": a, "candidate": b,
            "delta_candidate_minus_baseline": {
                k: None if a[k] is None or b[k] is None else round(b[k] - a[k], 6)
                for k in METRICS
            }}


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
    p.add_argument("--baseline-start", type=seconds, required=True)
    p.add_argument("--candidate-start", type=seconds, required=True)
    p.add_argument("--duration", type=seconds, required=True)
    p.add_argument("--max-gap", type=seconds, default=750_000_000)
    args = p.parse_args()
    if not args.duration or not args.max_gap:
        p.error("--duration and --max-gap must be positive")
    try:
        result = compare(args.baseline, args.candidate, args.baseline_start, args.candidate_start,
                         args.duration, args.max_gap)
    except (OSError, ValueError) as exc:
        print(f"Comparison refused: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
