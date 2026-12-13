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
- Resource-read wall/CPU duration and elapsed sample midpoint. These costs
  exclude serializing and writing JSON. A stalled read skips missed slots
  instead of producing a burst of backlog samples.

There are no GPU or frame-pacing measurements here. Keep the engine's
present-frame trace separately; do not assume the sampler and game clocks
share an epoch or treat these samples as Linux PSS/swap. For a first
Windows A/B, repeat matched route segments and inspect both sources before
asserting a reduction in stutter.
