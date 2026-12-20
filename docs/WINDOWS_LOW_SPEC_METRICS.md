# Windows resource sampling for low-spec A/B runs

Run the same engine build on the same machine, course, settings and cache state.
On Windows 10/11 x64, get the PID of the engine (not the launcher) from Task
Manager's Details tab. From the repo, use 64-bit Python 3.9 or later:

```powershell
py tools/windows-low-spec-metrics.py --pid 1234 --seconds 90 --interval 0.25 --output baseline.jsonl
```

Repeat with a new output filename for the candidate. The tool takes a
read-only handle to that one process, skips samples after exit, and will not
overwrite a previous capture. It does not collect paths, command lines or
game files. To capture course loading, start sampling before entering the
course. Use the same interval and a repeatable start point for both runs;
elapsed time is relative to each sampler's start.

Each JSON line records:

- Working set: current resident bytes including shared pages; the peak
  is the process-lifetime peak, not a per-race peak.
- Private committed bytes: a charge for private memory, not private
  resident memory or bytes actually swapped to disk. See Microsoft's
  [process memory counter definitions](https://learn.microsoft.com/windows/win32/api/psapi/ns-psapi-process_memory_counters_ex).
- Cumulative user and kernel CPU time in nanoseconds and cumulative page
  faults (soft and hard together). For CPU use, divide the change in summed
  CPU time by elapsed real time; 1.0 represents one busy core. The page-fault
  counter is a 32-bit value and can wrap in long sessions.
- Process creation time from the same read-only handle, in Windows FILETIME
  nanoseconds. It distinguishes reused PIDs when paired with the PID; it is
  not the clock used for aligning samples and does not identify the binary.
- Resource-read wall/CPU duration and elapsed sample midpoint. These costs
  exclude serializing and writing JSON. A stalled read skips missed slots
  instead of producing a burst of backlog samples.

With the updated engine, set `KARTRECOMP_LOW_SPEC_PRESENT_CSV` to a fresh
output filename before launching. The frame CSV's `monotonic_ns` and `pid`
can be matched to those fields in the sampler rows labeled
`clock=windows-qpc`. Both use the local Windows system's
[performance counter](https://learn.microsoft.com/en-us/windows/win32/sysinfo/acquiring-high-resolution-time-stamps).
Match only the **same run and process**; never compare absolute timestamps
across machines, boots, or captures from separate runs. A zero/missing stamp
or PID is not matchable. The sampler timestamp is the midpoint of the
resource read, not the instant a counter changed. Keep the two files
together and use the same capture settings in both A/B trials.

The frame CSV measures native queue-present return times, not scanout or GPU
execution. The sampler has no GPU counters, Linux PSS, or actual swap use.
The combined data path still requires a live Windows check.

## Compare one pair of matched captures

Align identical track events by reviewing the two recordings/traces. Use
elapsed times relative to **each** sampler's start; choose the same amount
of race time for both. For example, if the same track marker is at 6 seconds
in the baseline capture and 8 seconds in the candidate:

```powershell
py tools/compare-windows-resources.py baseline.jsonl candidate.jsonl --baseline-start 6 --candidate-start 8 --duration 15
```

The JSON separates median working set, sampled peak working set, median
private commit, sampled peak private commit, average CPU cores over the
observed interval, and page faults per second. Deltas are candidate minus
baseline. The process-lifetime memory peak is deliberately not used as
a segment peak. The tool rejects weak coverage, restarts/counter resets,
the same file twice, different requested intervals when both are known, or
observed median intervals differing by more than 25%. The report records
`requested_interval_ns` separately; it is null for older captures. The
requested interval is the grid spacing, not proof that no slots were missed.
`sampling_grid` reports empty slots and the longest consecutive run of empty
slots between the first and last complete reads in each window. It bins by
read start, not midpoint, and stays null for older captures. It does not count
unobserved leading or trailing slots or change the cadence acceptance check.
The tool excludes reads crossing a selected boundary from resource peaks. A wrapped
page-fault counter yields no fault-rate comparison. Both comparison modes
report `p95_read_wall_ms` for samples fully inside each window. Optional
`--max-sampler-p95-ms` rejects the pair when either run exceeds the chosen
budget. `sampler_complete_read_cost` reports total read wall and CPU time,
95th-percentile read CPU time, and read CPU as mean cores over the whole matched
window (0.03 means 3% of one core). These are measured read costs only: they
exclude serialization, sleeps and partial reads, and are not engine CPU time
or a pass/fail criterion. The separate `boundary_read_overhead` section counts reads crossing the
start or end and reports their total and largest overlap in milliseconds, clipped
to the selected window. Those reads do not enter the p95 gate or resource peaks.
This is the wall cost of reading resource counters, not the
sampler's impact on game frame times, and excludes JSON writes.

Compare several interleaved runs of the same build, machine and course.
For the texture-preload test, change only `KARTRECOMP_NATIVE_TEX_BATCH_MIB`
(unset versus `32`) with preload active. Compare course entry and steady
racing separately, check texture timing visually, and report frame pacing
and available GPU counters from their separate traces, not from this tool.

## Anchor both reports to the same track event

With matching QPC resource and present logs, identify the frame showing the
same track event in each run. The numbers need not match. Start the resource
sampler before that event and record past the entire window:

```powershell
py tools/compare-windows-resources.py baseline.jsonl candidate.jsonl --baseline-present base.csv --candidate-present cand.csv --baseline-first-frame 340 --candidate-first-frame 420 --duration 15
```

The `present` section adds median, p95 and p99 queue-present intervals for each
run. The first frame's interval is excluded because it started before the
selection. A missing end, skipped frame inside the selection, inconsistent
clock, different PID, or weak resource coverage prevents the comparison. Each interval
that overlaps the selection must agree with the elapsed QPC time within 5 ms.
This includes a stall crossing the right edge; it remains separate from the
percentiles for complete intervals. `max_observed_present_gap_ms` is the
longest QPC gap inside the selected span, counting only the in-window portion
of the last interval. If the next present arrives 500 ms after the last one but
only 240 ms fall inside the window, the trailing gap contributes 240 ms. Use this
to flag time without a present, not to infer swap, scanout or GPU stalls.
`longest_observed_slow_streak_30hz_ms` sums consecutive QPC gaps longer
than 1/30 second. The last gap joins the streak only if its in-window portion
exceeds that budget on its own. For example, 40 ms and 60 ms back to back
plus 140 ms of a trailing gap give a 240 ms observed streak, while the
complete-interval streak remains 100 ms. The paired result reports the change
in the observed streak separately from p95/p99.
`observed_excess_over_30hz_ms` sums the part of each observed QPC gap beyond
1/30 second, including only in-window time from the trailing gap. Two
separate 50 ms gaps contribute about 33.33 ms total, even if neither is the
longest stall. The A/B delta compares this accumulated excess over equal
windows. It is not a count of dropped frames or a measure of display scanout.
The complete-interval median, maximum, p95/p99 and slow-frame streaks use
QPC endpoint differences and exclude the trailing partial interval. The CSV
interval is checked for consistency, not used to classify slow frames. This
keeps legacy clock skew from moving a frame across a pacing threshold. The
trailing diagnostic still displays its original `recorded_interval_ms`.
Re-record a trace if the clocks disagree. New engine captures derive both
values from one QPC reading per present. The 5 ms tolerance remains for older logs.
The timestamps align CPU and RAM with the chosen frames; they don't establish
what caused a stall. The CPU-per-presentation estimate uses only queue
completions after the first and through the last CPU sample midpoint; it is
null when that span contains no completion. Launch the engine separately for each run. The frame-anchored comparator
rejects a changing creation time within either resource file and rejects
the same PID plus creation time across both files, even with different
filenames. Older captures without creation times remain readable, with
`process_lifetimes_checked: false`. This check cannot prove the two runs
used the same executable or settings. The full Windows capture still needs
a live test.

Add `--texture-batch-ab` to the frame-anchored command for the unset vs
32 MiB comparison. It verifies 0 and 32 in the CSVs in that order and
includes in-window changes in batch splits, oversized requests, deferred
bursts and skipped draws. With a 0 MiB budget, batch splits and oversized
requests must stay zero. The first marker beyond the cutoff must still
have the expected budget and continuous counters, but its counter deltas
are not added to the measured window. Unchanged counters do not prove that prefetch was
disabled or that textures appeared at the same time; check preload settings
and visual timing separately. The frame report also counts intervals longer
than the 30 Hz frame budget and longer than 50 ms, with the longest consecutive
run in both frames and milliseconds. These are queue-present timings.

Both elapsed and frame-aligned comparisons reject PID or process creation
changes anywhere in a resource capture, even outside the selected window.
When both captures record PID and creation time, two files from the same
process lifetime are rejected. Legacy elapsed captures without these fields
remain readable but cannot establish independent launches.
