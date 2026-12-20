# mk8dx-lite — low-end PC benchmark protocol

**Date:** 2026-12-09 (broadened project scope)  
**Branch:** `low-spec-optimization`  
**Status:** protocol and ISA-safety work in progress; minimum hardware requirements are not established.

This document defines how the project measures improvements across low-end PCs. Select representative configurations with older or entry-level x86-64 CPUs, integrated or entry-level discrete Vulkan GPUs, and varied available memory. No particular CPU, GPU vendor or RAM capacity is a prerequisite for the project goal; actual compatibility and minimum requirements must be measured. Separate synthetic checks, historical results, and real-game measurements. All hardware-specific measurements are kept separate from project-wide acceptance criteria.

## 1. Acceptance gates before performance claims

A frame-rate result is meaningful only after all of the following are true:

1. A clean checkout builds the intended first-party translator, engine/runtime and renderer without missing-source workarounds or empty stubs.
2. The build translates game instructions ahead of time into native x86-64 code. During gameplay there is no JIT, no AArch64 instruction interpreter and no guest-instruction fallback. A runtime dispatcher may select only blocks/functions already compiled into validated native modules; a missing target fails explicitly.
3. The real game modules load with a verified ABI and module manifest. The acceptance report proves that the tested session remained fully AOT-covered.
4. The CPU backend is independent of Suyu/Yuzu runtime, kernel and GPU-emulation code. The final graphics backend is native NVN-to-Vulkan, not Maxwell emulation.
5. The same game build, settings, content version and benchmark scenario can be reproduced between A/B runs.

**Current blocker:** the historical corrupt-image termination gate was resolved in engine CI [47737979395](https://github.com/kbdfh98uv/Racing-8-DX-Recomp/actions/runs/47737979395); later engine CI [47824569541](https://github.com/kbdfh98uv/Racing-8-DX-Recomp/actions/runs/47824569541) passed at 63f6cf0. Revalidate the complete current patch stack with matching engine/CLI identities. Real title, Windows engine and physical low-end PC acceptance remain open. The existing-engine delivery track may collect explicitly labeled interim A/B evidence, but it cannot close the independent architecture or final release gates.

## 2. CPU ISA policy

The portable minimum is **x86-64 baseline (SSE2)**. Higher ISA levels are optional and selected only when the full level is available.

| Build target | Purpose | Rule |
|---|---|---|
| `x86-64` | Mandatory compatibility baseline; includes SSE2 | Must remain runnable without AVX2 |
| `x86-64-v2` | Optional intermediate level | Select only after full v2 detection |
| `x86-64-v3` | Optional AVX2-class level | Select only after full v3 detection, including OS-enabled vector state |

Do not infer x86-64-v3 support from AVX2, BMI2 and FMA alone. The v3 level includes additional requirements such as AVX, BMI1, F16C, LZCNT and MOVBE; runtime detection must test the complete ABI level. GCC documents `__builtin_cpu_supports` for the x86 ISA levels, and the x86-64-v3 feature set is defined by the x86-64 psABI. References: [GCC x86 built-ins](https://gcc.gnu.org/onlinedocs/gcc-12.1.0/gcc/x86-Built-in-Functions.html), [GCC x86 options](https://gcc.gnu.org/onlinedocs/gcc/x86-Options.html), [Debian ISA level checks](https://sources.debian.org/src/isa-support/27/isa-list/).

The current `BuildRunner::TargetArch()` change uses the complete `x86-64-v3` / `x86-64-v2` compiler built-ins when available and otherwise falls back to `x86-64`. That conservative fallback is important for compiler platforms without a complete runtime-level probe. An explicit `KARTRECOMP_TARGET_ARCH` override may lower the level for compatibility/A-B testing, but it cannot exceed the host-detected level; `native` and unsupported overrides are rejected before build. This keeps an override from producing code the current machine cannot execute.

CPU scheduling tune is not an instruction-set guarantee. Keep it constant when comparing `-march=x86-64` with an optional ISA level; compare generic and CPU-specific tuning separately.

## 3. Test ladder

### A. Synthetic compiler smoke test

`the synthetic compiler smoke test` compiles a small deterministic integer/floating-point fixture with Clang and GCC at `-O0`, `-O2` and `-O3`. It now always tests the x86-64/SSE2 baseline and adds x86-64-v2 and x86-64-v3 independently only when the host can execute each level. It checks a deterministic checksum and records binary size.

This test proves only that these synthetic variants compile and produce the same result on the test host. It does **not** measure the game, validate the AArch64 translator, prove whole-image coverage or predict frame rate. The 2026-12-05 local run of the checked-in test logic passed 72 variants (Clang and GCC; x86-64, x86-64-v2 and x86-64-v3) on a separate x86-64 host. This is a synthetic correctness check only, not an engine build and not a game-performance measurement; it must not be entered in the performance table below.

### B. Translator/runtime correctness

Before game profiling, tests must cover:
- AArch64 instruction semantic tests, including scalar/vector and floating-point edge cases.
- Static coverage accounting for all executable ranges and all supported modules.
- Unsupported instructions fail during export/build, never defer to a guest interpreter.
- Direct and computed branch dispatch resolve only into already compiled native code.
- Unknown targets, ABI mismatch, corrupted/stale modules and code-integrity mismatches fail explicitly.
- No JIT/interpreter symbol or fallback path is reachable in the packaged runtime.

### C. Real low-end PC game runs

Use the same clean game build and benchmark scenario for each variant. Capture at least five independent runs after one warm-up run. The current effects TAS in `tools/make-menu-tas.py --effects` has a known player-kart wall-sticking issue; it may be used for carefully controlled A/B comparisons only while unchanged, but not for absolute performance claims. Fix or replace it before publishing absolute game performance.

Run these comparisons separately:

1. **ISA A/B:** `-march=x86-64` versus the detected optional ISA level, with the same compiler version, the same scheduling tune, optimization levels, hot/cold function lists and runtime settings.
2. **Scheduling tune A/B:** generic versus an explicitly selected CPU-specific tune, with the same `-march` and all other settings fixed.
3. **Optimization A/B:** hot-code `-O2` versus `-O3`, with ISA and tune fixed.
4. **Renderer A/B:** only after CPU backend results are stable; vary resolution/render scale, shader cache state and renderer settings independently.

Do not combine an ISA change, compiler change, renderer change and different game update in one A/B pair.

## 4. Required measurements

For every run, record:

| Area | Required data |
|---|---|
| Identity | Git commit, branch, engine/runtime version, translator/export hash, game update identifier |
| Hardware/software | CPU model and microcode, detected ISA level, RAM, kernel/OS, compiler version, graphics driver and version, Vulkan device/API |
| Build | wall time, compiler job count, peak RSS, swap-in/out, generated C size, object/module size |
| CPU | frame-time p50/p95/p99, 1% low, average FPS, game-thread CPU time, thread/core profile split |
| GPU | GPU frame time and per-pass Vulkan timestamp queries, resolution, render scale, shader/pipeline cache cold/warm |
| Memory | process RSS/PSS over time, guest-memory backing, host heap, peak while loading and during a race |
| Reliability | crashes, validation errors, visual mismatches, coverage report, unsupported-instruction count |

Report the median across runs and the range. Keep per-run raw logs so a mean does not hide a noisy session. A result within the run-to-run noise band is **inconclusive**, not a win. The previous desktop report observed more than 3% variation between some runs; measure the noise band on each tested configuration independently.

On memory-constrained PCs, never blindly increase compile parallelism. The build runner budgets roughly 2 GiB per compiler job and refuses to start below its configured free-memory threshold. Record actual peak memory and swap activity, and use the smallest job count that avoids sustained swapping.

## 5. Performance table — intentionally empty

Record results by exact hardware configuration only after the build passes the applicable strict AOT acceptance gates. Do not extrapolate one machine's measurements to the whole low-end category.

| Commit / variant | Hardware | ISA | Tune | Runs | p50 / p95 / p99 frame time | 1% low | CPU / GPU split | Peak RAM / swap | Verdict |
|---|---|---|---|---:|---|---:|---|---|---|
| — | — | — | — | — | — | — | — | — | Not measured |

## 6. Interpretation rules

- A synthetic checksum pass is a compiler-correctness smoke test, not a performance win.
- A result on one CPU/GPU/driver configuration does not certify another configuration.
- A menu average FPS is not a race frame-time profile.
- GPU utilization is not GPU time; use Vulkan timestamp queries per pass where supported.
- A faster mean with worse p95/p99 or 1% lows is not automatically an improvement.
- A runtime/driver setting that helps one Mesa release may regress another; record exact versions.
- Do not claim a given frame rate on low-end PCs without identifying the tested configurations and repeating real-game runs that meet the target with verified full AOT coverage and no interpreter/JIT path.


### Audit follow-up: reporting

Per-second replay FPS samples must never be called a native frame 1% low. The replay tool retains all samples, rather than choosing an FPS-dependent warm-up cutoff. For a measured race, select matched contiguous native frame ranges and use the `frames` or `present` command in `tools/low-spec-metrics.py`; it reports mean FPS, mean of the slowest 1% converted to FPS, nearest-rank p95/p99 frame duration and worst frame. Use five alternating matched runs per variant for the audit. Native present-return timing is not a display scanout measurement.

For Linux race captures, start one resource sampler at the same point in every run, using the **engine** PID:

```sh
python3 tools/low-spec-metrics.py resources ENGINE_PID run-resources.jsonl --seconds 180 --interval 1
```

Each row samples PSS, swap, per-DRM-client GPU counters and system pressure from one process-tree snapshot. Use `elapsed_s` for the capture timeline and `sample_ms` to check wall time spent sampling. `sample_cpu_ns` records sampler process CPU time during the read, not CPU charged to the engine. Treat the largest PSS sample as a sampled peak, not a high-water mark. On integrated graphics, DRM memory can overlap system RAM; don't add it to PSS. Empty DRM counters do not mean zero GPU memory. Resource rows are not individual frame measurements.

On Linux, collect both logs with the same engine process on the same host and boot.
The resource sampler records a fingerprint of the random Linux boot ID, not the raw ID or a persistent machine identifier.
Resource and joint A/B comparisons reject conflicting fingerprints, including mixed captures after a reboot.
Older or partial captures still work, but `linux_boot.all_samples_matched` is false when any included sample lacks the fingerprint.
This check applies to resource logs; still verify that each present log came from the same engine run. With current builds, pair the selected frame range with the resource samples on the shared monotonic clock:

```sh
python3 tools/low-spec-metrics.py timeline run-present.csv run-resources.jsonl --first 1000 --last 4000 --max-gap 1.5
```

The command checks process IDs and selects samples whose timestamps fall between the first and last recorded presents (end exclusive). Frame intervals still describe present returns, not display scanout. The first marker anchors the window but its interval is excluded. Every subsequent reported interval must agree with the elapsed monotonic time between its two markers within 5 ms. If they disagree, recapture rather than comparing frame pacing against a mismatched resource window. The paired report calculates pacing from the monotonic marker differences, so small legacy clock skew does not move frames across a slow-frame threshold. The separate `present` command still uses the CSV intervals. The resource report shows the observed samples, not interpolated per-frame values. Logs without timestamps remain readable by the separate commands but cannot be paired.

For GPU memory alongside those frame, CPU and RAM measurements, add `--drm-driver i915 --drm-counter drm-resident-memory` if that exact counter appears in your resource log. If there are multiple GPUs, add `--drm-device` with the PCI address shown for the intended client. The report gives sampled median and peak bytes for one stable engine-owned client and rejects missing or ambiguous readings rather than assuming zero. `drm-total-*` counts requested buffers and is not the same as `drm-resident-*`. On integrated graphics do not add either to PSS. [Linux DRM memory counter definitions](https://docs.kernel.org/gpu/drm-usage-stats.html#memory).

For per-client GPU activity, pass `--drm-engine drm-engine-render` with `--drm-driver i915` if that engine time field appears in the capture. It can be used with or without `--drm-counter`. The report divides the selected engine's busy-time change by the observed time span and hardware engine count (one if the driver does not report it). It keeps the highest reading observed within the window through driver counter dips and reports the dip count. This is approximate client activity for one engine class, not total GPU use or clock speed. Do not rank A/B results on busy percentage alone: lower could mean less work or fewer draws. A missing field or changed client is an error, not zero activity. [Linux DRM utilization counters](https://docs.kernel.org/gpu/drm-usage-stats.html#utilization).


Compare the same capture-relative gameplay window across at least three independent runs per variant. For 1 s sampling, allow up to 1.5 s between samples (including the boundaries of the window):

```sh
python3 tools/low-spec-metrics.py compare-resources --start 15 --end 135 --max-gap 1.5 \
  --baseline base-{1,2,3}.jsonl --candidate candidate-{1,2,3}.jsonl
```

The example excludes startup and compares RAM and swap during seconds 15 through 135 (end exclusive). Align capture start with the same replay marker and keep the sampling interval, host load and game settings fixed. The tool rejects partial windows, missing PSS data and duplicate input files. It reports per-run median and peak PSS, peak proportional swap, and minimum host RAM available (host context, not a process counter). Non-overlap between runs is a regression screen, not proof of a gain. Use the separate native-present comparison for frame pacing.

For each run, the resource and matched-timeline comparisons also report `host_swap_io`: pages swapped in and out system-wide between the first and last accepted resource samples, with the observed span in seconds. This is separate from the process tree’s peak SwapPss, which measures occupancy. A null value means the counters were not available throughout the window; zero means no change was observed. Host swap I/O does not identify which process swapped or prove that swapping caused a particular stall.

Keep the host swap setup fixed across A/B repetitions. To record its context
outside the timed race sampler, run this at equivalent boundaries:
```sh
python3 tools/low-spec-metrics.py swap-context > run1.swap-before.json
# Run the existing capture without changing swap settings.
python3 tools/low-spec-metrics.py swap-context > run1.swap-after.json
```
The snapshot redacts swapfile paths and lists capacity, occupancy and priority.
For standard active `/dev/zramN` devices, `zram_allocated_bytes` is the host
RAM allocated by zram, including overhead (kernel
[`mm_stat` documentation](https://docs.kernel.org/admin-guide/blockdev/zram.html#stats)).
It is neither the configured capacity nor game memory. Do not add it to PSS
or SwapPss, and do not infer disk backing for unrecognized device aliases.
Null allocation means unavailable or not applicable; only a reported zero is
a measured zero. The two snapshots are context, not an in-race peak.

Add `--cpu` to compare average CPU demand for the engine process, excluding child processes. One core means one CPU-second per wall-clock second; the value can exceed one. The calculation uses the change in cumulative user plus kernel CPU time between the first and last sample inside the window, and reports that measured duration. Use fresh captures: older files lack CPU data. Lower CPU demand alone does not show improved performance if the run also did less work or presented fewer frames. The per-run CPU breakdown reports `user_avg_cores` and `system_avg_cores` from the same samples, without additional kernel reads. They are diagnostic values, not independent scores: kernel-mode time is CPU time charged to the measured process, not I/O wait, total driver work, or system-wide kernel CPU. Legacy captures and missing, inconsistent or reset split counters report `null` for the breakdown without changing the aggregate. [Linux process CPU accounting](https://man7.org/linux/man-pages/man5/proc_pid_stat.5.html).

The Linux timeline also reports `engine_cpu_per_present` for each run. It
divides the sampled engine process CPU time by the number of native present
returns after the first usable resource sample and through the last one.
It shows the count and share of the selected window covered by the CPU
samples. No returns means the ratio is null, not zero. This is aggregate
CPU demand per completed present, not CPU latency for an individual frame,
GPU time or a scanout measurement. Compare similar coverage and identical
workloads; short windows have proportionally larger boundary and CPU tick
rounding effects. No additional sampler reads are needed.

The same process samples report `engine_page_faults` for each run: counts of
minor faults (no I/O required) and major faults (I/O required) between the first
and last usable sample, with the sampled duration. They exclude child
processes. Missing or reset counters produce `null`, not zero. Major faults may
come from mapped files as well as swap; counts alone do not show that they
caused a hitch. Compare them with pacing, swap I/O and memory pressure rather
than treating them as an optimization score.



For A/B comparison, run `tools/low-spec-metrics.py compare --baseline BASE1.json BASE2.json BASE3.json BASE4.json BASE5.json --candidate FORK1.json FORK2.json FORK3.json FORK4.json FORK5.json` on the individual `present` summaries. When supplied by every run, p95/p99 durations are compared in milliseconds (lower is better). Regenerate older summaries before mixing them with newer ones. Non-overlap is a screening signal, not proof of significance or whole-project hardware certification.

Inspect `frame_budget_streaks` alongside the percentiles. It reports how many
native present intervals strictly exceeded the 60 FPS budget (16.67 ms), the
30 FPS budget (33.33 ms), or 100 ms, and how many consecutive intervals
were over each threshold in the longest streak. The A/B report includes the
share of intervals per run because matched windows can have different frame
counts. `over_budget_excess_ms` sums only time above the threshold: two
120 ms intervals contribute 40 ms above the 100 ms budget, not 240 ms.
`longest_slow_span_ms` measures the elapsed time of the longest uninterrupted
stretch above the threshold. The stretch with most elapsed time can differ
from the one with the most intervals. For paired captures the first marker
only delimits the window; the interval that ended there is not counted.
These figures describe present-return pacing, not dropped display frames or
the cause of a delay. They do not rank builds. Older summaries leave
unrecorded values unknown rather than treating them as zero.

When Linux exposes `Pss_Anon`, `Pss_File` and `Pss_Shmem` in
[`smaps_rollup`](https://docs.kernel.org/filesystems/proc.html), the reports
add `pss_composition` for the same complete process-tree samples. Read
`at_total_peak_kib` to see anonymous, file-backed and shared-memory PSS at
the first observed total PSS peak. `component_peaks_kib` lists each category's
own observed peak; they may occur at different times and must not be summed.
Rounding can make the three values at one sample differ slightly from total
PSS. If any selected sample lacks a category, the composition is unknown,
not zero. This uses the existing reads and is not a GPU-memory measurement.

The resource and timeline reports include system-wide
[Linux PSI](https://docs.kernel.org/accounting/psi.html) for memory
(`host_memory_pressure`), CPU scheduling (`host_cpu_pressure`), and I/O
(`host_io_pressure`). `some_ms` is the time when at least one task was
waiting on that resource. For memory and I/O, `full_ms` is the time when all
non-idle tasks were stalled together. CPU has no system-wide `full_ms`,
even when the kernel prints a zero. These are deltas between the first and
last complete samples inside the selected window; `sampled_s` is that span,
not the entire race window. A missing, malformed, or reset counter makes
only its resource's field null, not zero. This context can help distinguish
host contention from game resource usage but cannot prove the cause of a
hitch, identify the stalled process, or rank builds. No extra sampler reads
are needed; old captures with the raw PSI text also work.

### Joint Linux A/B: native pacing and resource pressure

To compare both at once, pass the present CSV and resource JSONL from the
**same engine session** per repetition. This command uses the same inclusive
native present range in all runs. Use it only when your replay markers confirm
that range covers the same gameplay in each run; a matching frame number alone
does not identify the same point in a race.

```sh
python3 tools/low-spec-metrics.py compare-timeline --first 1000 --last 4000 --max-gap 1.5 \
  --baseline base-1.csv base-1.jsonl --baseline base-2.csv base-2.jsonl --baseline base-3.csv base-3.jsonl \
  --candidate opt-1.csv opt-1.jsonl --candidate opt-2.csv opt-2.jsonl --candidate opt-3.csv opt-3.jsonl
```

Three runs per group are the minimum; use five alternating runs for an audit.
Use the same hardware, game settings, content and cache state. The output lists
per-run sampling coverage and independent comparisons for frame timing, engine
CPU demand, PSS and swap. If you also pass
`--drm-driver i915 --drm-counter drm-resident-memory`, the report compares
that exact counter separately and expects one common GPU device across runs.
A PSS reduction with a p99 regression is a tradeoff, not a performance win.
No result from the tool verifies a race, graphical fidelity or M3 by itself.

### Optional texture prefetch memory target

`KARTRECOMP_NATIVE_TEX_BATCH_MIB=32` adds an estimated CPU memory target to
the existing texture count per prefetch batch. The default is off. This is not
a process-wide cap: a single oversized texture is decoded on its own, and the
estimate does not cover replacement packs, retained staging buffers, GPU
memory or other engine allocations. Compressed ASTC jobs include estimated
RGBA expansion.

Compare the same engine with the option unset versus set, leaving worker count,
batch count and texture time budget unchanged. The present CSV records the
effective target as `texture_batch_mib` (0 means off). Pass
`--expect-texture-batch-mib 32` to reject missing, inconsistent or mislabeled
captures. This checks configuration. The comparison also rejects conflicting
same-boot fingerprints of the executable file (including file revision metadata).
Launch the same installed file for every repetition rather than copying the
binary between runs. The sampler checks metadata without reading executable
contents; it does not verify loaded libraries. Old or partial logs remain usable,
but `linux_executable.all_samples_matched` is false if evidence is incomplete.
New captures also report
`texture_batch_activity` per run: `splits` counts times the memory target
shortened a batch, and `oversized` counts individual textures processed despite
an estimate above the target. Read the count at the first selected frame
separately from the increase across the selected window: earlier activity can
come from menus or a previous race. If both counters stay at zero, the setting
didn't alter batching in that window. These are counts of decisions, not bytes,
visible texture readiness or performance measurements. Older CSVs remain usable
and report unknown activity rather than zero.

New CSVs also report `texture_deferral`: `prefetch_bursts` counts prefetch
bursts that postponed work at the wall-clock budget, and `skipped_draws`
counts draws omitted because a deferred texture was needed. Both counters
can increase with the memory target off. Compare the increase in the same
race segment across runs; earlier events are reported separately. These are
renderer events, not unique textures, dropped display frames, or proof of
when a texture became visible. Confirm any visible changes in the race.
Old CSVs without these counters report unknown deferral in the A/B output.

Check peak PSS during course
entry, the first seconds of frame pacing, and any change in when textures
appear. The time budget is checked between batches, so smaller batches can
change which textures are ready in a particular frame. Do not treat a memory
gain as a win if it causes visible regressions or worse stutter.

For the first seconds at course entry, start both captures before the marker.
Use the same sampling cadence in every run: for example, `250 ms`
(`--interval 0.25`, `--max-gap 0.45`) if the sampler's `sample_ms` cost
stays small. Each matched window reports median, p95 and maximum sampler
read time; use the optional `--max-sampler-p95-ms` with a budget chosen
before the A/B. With that limit, the tool rejects any repetition above
budget or missing duration data. Old captures can still be compared without
the gate and show unknown sampler cost. The separate `sampler_cpu` field
reports median, p95, maximum and total sampler CPU milliseconds for reads
started inside the window, including reads that straddle its finish. It does
not include logging or sleep, and is null if any selected read lacks CPU
timing. Wall time can include waiting; neither measurement proves how much
sampling changed the game's pacing. Run a sampler-off control if the margin
is small. A window needs at
least three complete samples. A read with a known duration that ends after the
window does not contribute to RAM, CPU or GPU figures; it still contributes to
the sampler overhead check. The report counts these reads separately as
`boundary_samples_skipped`. Exact frame-aligned captures also report
`boundary_read_overhead`: count, total time and the longest overlap of reads
crossing either marker, clipped to the matched window. This is separate from
RAM peaks and the p95 gate, and is null without exact frame-aligned read timing.
Legacy reads without duration are assigned to
the window by start time. Do not compare a faster-sampled peak to a slower-sampled one. The report shows the requested sampler sleep interval
and the median/maximum observed gap between samples within each window.
`--interval` is a sleep after a sample, not a guarantee of exact spacing.
`sampling_sleep_excess` reports the median, p95 and maximum of
`next_read_start - previous_read_end - requested_sleep` in milliseconds, using
only intervals between complete reads in the selected window. It is signed:
negative values indicate shorter intervals than the recorded sleep, and positive
values can include logging and scheduling time, not just scheduler latency.
It is null without exact read endpoints or sleep metadata, and does not affect
acceptance.
Both RAM-only and timeline A/B reject different recorded sleep intervals.
Legacy captures show an unknown requested interval; check their observed gaps
and recapture before drawing conclusions about peak RAM if cadence is uncertain.

If the same two replay markers land on different native present IDs, use a
separate inclusive frame range per run. Replace these example IDs with the
observed ones for the same gameplay start and end markers. Run a separate
comparison for later steady racing; do not average it into course entry.

```sh
python3 tools/low-spec-metrics.py compare-timeline --max-gap 0.45 --expect-texture-batch-mib 32 \
  --baseline-window base-1.csv base-1.jsonl 125 340 \
  --baseline-window base-2.csv base-2.jsonl 130 345 \
  --baseline-window base-3.csv base-3.jsonl 128 341 \
  --candidate-window opt-1.csv opt-1.jsonl 144 391 \
  --candidate-window opt-2.csv opt-2.jsonl 140 386 \
  --candidate-window opt-3.csv opt-3.jsonl 145 392
```

Do not combine these options with the single shared range. The report records
each run's selected range, frame count, internal pacing interval count and
sampling coverage. The first selected present is a time anchor: the interval
ending there began before the window and does not enter these timing metrics.
To include the stall going into a course, put the first marker before the load.
The standalone `present` command still summarizes all selected CSV rows. Different frame
counts are normal when pacing differs; manually verify that they represent the
same gameplay, compare runs from the same host and boot, and check texture
visibility independently.

### Detailed renderer CPU timings

The per-draw CPU profiler is off by default to avoid clock reads in the render loop.
Use `KARTRECOMP_NATIVE_CPU_PROFILE=1` for the periodic CPU section timings and
slow-record diagnostics, including CPU time spent on buffer snapshots.
Native-present CSV and resource collection do not
require this flag. Keep it off for the ordinary A/B comparison, or use the same
setting in both runs when diagnosing a bottleneck.

Elapsed resource comparisons check that a log's sampled engine PID and
start ticks do not change, even outside the selected time window. Captures
with a complete boot fingerprint in the window are checked for repeated
engine lifetimes across files, including RAM-only comparisons. The
`engine_sessions_checked` count indicates coverage; legacy logs without
that metadata are not proof of independent launches.
