#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Linux process-tree memory samples and separate frame-time statistics."""
import argparse
from bisect import bisect_right
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import statistics
import shutil
import sys
import time


# The renderer samples steady_clock and CLOCK_MONOTONIC separately.
PRESENT_CLOCK_SKEW_MS = 5


def fields(path, wanted):
    result = {}
    for line in path.read_text().splitlines():
        key, sep, value = line.partition(':')
        if not sep or key not in wanted:
            continue
        parts = value.split(None, 1)
        if parts and parts[0].isdigit():
            result[key] = int(parts[0])
    return result


def preflight(profile, proc=Path('/proc')):
    """Read-only host snapshot for the default single-filesystem XDG profile."""
    memory = fields(proc / 'meminfo', PREFLIGHT_MEM_FIELDS)
    available = memory['MemAvailable']
    total = memory['MemTotal']
    # The current native builder admits one worker at 2 GiB of available RAM.
    # Do not treat swap capacity as additional available RAM.
    gate = 2 * 1024 * 1024
    probe = profile.expanduser().resolve()
    while not probe.exists():
        probe = probe.parent
    disk_free = shutil.disk_usage(probe).free
    cpuinfo = (proc / 'cpuinfo').read_text()
    model = next((line.partition(':')[2].strip() for line in cpuinfo.splitlines()
                  if line.startswith('model name') and ':' in line), None)
    return {'cpu_model': model, 'logical_cpus_available': len(os.sched_getaffinity(0)),
            'ram_total_mib': round(total / 1024, 1),
            'ram_available_mib': round(available / 1024, 1),
            'swap_used_mib': round((memory['SwapTotal'] - memory['SwapFree']) / 1024, 1),
            'build_ram_gate_mib': 2048, 'build_ram_gate_pass': available >= gate,
            'ram_shortfall_mib': round(max(0, gate - available) / 1024, 1),
            'profile_filesystem_free_gib': round(disk_free / (1024 ** 3), 2),
            'base_disk_budget_gib': 8, 'base_disk_budget_pass': disk_free >= 8 * 1024 ** 3,
            'note': 'Snapshot only. Default shared filesystem budget excludes copied game inputs, firmware and optional content. Existing mounts, storage overrides, cgroups and memory changes may alter the result. No game or Vulkan compatibility test.'}


def swap_context(proc=Path('/proc'), sys_block=Path('/sys/block')):
    """Read the host swap configuration without recording personal swapfile paths."""
    lines = (proc / 'swaps').read_text(errors='surrogateescape').splitlines()
    if not lines or lines[0].split() != ['Filename', 'Type', 'Size', 'Used', 'Priority']:
        raise ValueError('invalid /proc/swaps header')
    devices = []
    seen = set()
    for line in lines[1:]:
        if not line.strip():
            continue
        columns = line.rsplit(None, 4)
        if len(columns) != 5:
            raise ValueError('invalid /proc/swaps row')
        filename, kind, size, used, priority = columns
        if (not filename.startswith('/') or filename in seen or kind not in ('partition', 'file') or
                not all(re.fullmatch(r'[0-9]+', value) for value in (size, used)) or
                not re.fullmatch(r'-?[0-9]+', priority)):
            raise ValueError('invalid or duplicate /proc/swaps row')
        size_kib, used_kib = int(size), int(used)
        if used_kib > size_kib:
            raise ValueError('invalid /proc/swaps usage')
        seen.add(filename)
        device = dict(type=kind, size_kib=size_kib, used_kib=used_kib, priority=int(priority),
                      zram_device=None, zram_allocated_bytes=None)
        # Standard zram block names only. An unrecognized alias is not
        # evidence that a swap entry goes to disk.
        match = re.fullmatch(r'/dev/(zram[0-9]+)', filename) if kind == 'partition' else None
        if match:
            name = match[1]
            device['zram_device'] = name
            try:
                values = (sys_block / name / 'mm_stat').read_text(encoding='ascii', errors='replace').split()
                if len(values) >= 3 and all(re.fullmatch(r'[0-9]+', value) for value in values[:3]):
                    # bytes allocated by zram, including overhead; not disk size or SwapPss.
                    device['zram_allocated_bytes'] = int(values[2])
            except OSError:
                pass
        devices.append(device)
    return dict(monotonic_ns=time.clock_gettime_ns(time.CLOCK_MONOTONIC), devices=devices,
                note='Host snapshot, not game memory. Do not add zram allocation to process SwapPss. '
                     'Null zram allocation is unknown or not applicable, not zero.')


def descendants(root, proc):
    parents = {}
    for p in proc.iterdir():
        if not p.name.isdigit():
            continue
        try:
            # stat comm may contain spaces and parentheses; the last ')' ends it.
            tail = (p / 'stat').read_text().rsplit(')', 1)[1].split(None, 2)
            parents.setdefault(int(tail[1]), []).append(int(p.name))
        except (OSError, ValueError, IndexError):
            continue
    todo, seen = [root], set()
    while todo:
        pid = todo.pop()
        if pid in seen:
            continue
        seen.add(pid)
        todo.extend(parents.get(pid, ()))
    return seen


# Look for the two swap counters without tokenizing unrelated vmstat lines.
VMSTAT_SWAP_LINES = re.compile(r'^[ \t]*(?:pswpin|pswpout)(?=[ \t]|$)[^\n]*', re.MULTILINE)


def swap_page_counts(vmstat):
    counters = {}
    for match in VMSTAT_SWAP_LINES.finditer(vmstat):
        key, value = match[0].split()
        counters[key] = int(value)
    return counters['pswpin'], counters['pswpout']


PSS_KINDS = {'anon': 'Pss_Anon', 'file': 'Pss_File', 'shmem': 'Pss_Shmem'}
SAMPLE_MEM_FIELDS = frozenset(('MemAvailable', 'SwapTotal', 'SwapFree'))
PREFLIGHT_MEM_FIELDS = SAMPLE_MEM_FIELDS | {'MemTotal'}
ROLLUP_FIELDS = frozenset(('Pss', 'SwapPss', *PSS_KINDS.values()))


def sample(root, proc=Path('/proc'), *, pids=None):
    memory = fields(proc / 'meminfo', SAMPLE_MEM_FIELDS)
    swap_in, swap_out = swap_page_counts((proc / 'vmstat').read_text())
    pss = swap_pss = count = missing = 0
    components = dict.fromkeys(PSS_KINDS, 0)
    for pid in descendants(root, proc) if pids is None else pids:
        try:
            m = fields(proc / str(pid) / 'smaps_rollup', ROLLUP_FIELDS)
            if 'Pss' not in m or 'SwapPss' not in m:
                missing += 1
                continue
            pss += m['Pss']
            swap_pss += m['SwapPss']
            count += 1
            if components is not None:
                for kind, key in PSS_KINDS.items():
                    if key not in m:
                        components = None
                        break
                    components[kind] += m[key]
        except OSError:
            missing += 1
    return dict(processes=count, missing=missing, pss_kib=pss, swap_pss_kib=swap_pss,
                pss_components_kib=components if count and not missing else None,
                mem_available_kib=memory['MemAvailable'],
                swap_used_kib=memory['SwapTotal'] - memory['SwapFree'],
                pswpin_pages=swap_in, pswpout_pages=swap_out)


def gpu_sample(root, proc=Path('/proc'), *, pids=None):
    """Keep per-DRM-client counters; do not sum memory across shared clients or with PSS."""
    clients = {}
    unreadable = 0
    unidentifiable = 0
    for pid in sorted(descendants(root, proc) if pids is None else pids):
        try:
            entries = list((proc / str(pid) / 'fdinfo').iterdir())
        except OSError:
            unreadable += 1
            continue
        for entry in sorted(entries):
            try:
                raw = entry.read_text()
            except OSError:
                unreadable += 1
                continue
            # Pipes, sockets, and other ordinary fdinfo entries have no DRM fields.
            # Avoid splitting lines on the overwhelmingly common negative path.
            if 'drm-' not in raw:
                continue
            drm = {}
            for line in raw.splitlines():
                key, sep, value = line.partition(':')
                if sep and key.startswith('drm-'):
                    drm[key] = value.strip()
            if not drm:
                continue
            if not drm.get('drm-driver') or not drm.get('drm-client-id', '').isdigit():
                unidentifiable += 1
                continue
            # drm-client-id is unique globally, or within drm-pdev when present.
            key = (drm['drm-driver'], drm.get('drm-pdev', ''), drm['drm-client-id'])
            record = clients.setdefault(key, {'driver': key[0], 'device': key[1],
                                              'client_id': key[2], 'owners': [], 'counters': {}})
            record['owners'].append({'pid': pid, 'fd': entry.name})
            # Readings from duplicate descriptors may differ slightly in time.
            # Keep the most recently read record, rather than adding duplicate counters.
            record['counters'] = {k: v for k, v in drm.items()
                                  if k not in ('drm-driver', 'drm-pdev', 'drm-client-id')}
    pressure = {}
    for resource in ('cpu', 'memory', 'io'):
        try:
            pressure[resource] = (proc / 'pressure' / resource).read_text().strip()
        except OSError:
            pressure[resource] = None
    return {'clients': list(clients.values()), 'unreadable': unreadable,
            'unidentifiable': unidentifiable, 'system_pressure': pressure}


def process_stat(pid, proc):
    """Return starttime, user/system ticks and minor/major faults, excluding children."""
    try:
        # Field 22 (starttime) is at offset 19 after the command field.
        # Later stat fields are not needed for the per-sample identity or counters.
        tail = (proc / str(pid) / 'stat').read_text().rsplit(')', 1)[1].split(None, 20)
        if tail[0] in ('Z', 'X'):
            return None
        # starttime, utime, stime, minflt, majflt; no child counters.
        return tuple(int(tail[i]) for i in (19, 11, 12, 7, 9))
    except (OSError, ValueError, IndexError):
        return None


def linux_boot_fingerprint(proc):
    """Identify a boot without recording the raw kernel ID or a stable host ID."""
    try:
        raw_id = (proc / 'sys/kernel/random/boot_id').read_text(encoding='ascii').strip().lower()
    except (OSError, UnicodeError):
        return None
    if not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', raw_id):
        return None
    return hashlib.sha256(raw_id.encode('ascii')).hexdigest()


def linux_executable_signature(pid, proc):
    """Stat the executable without reading its name or warming its pages."""
    try:
        info = (proc / str(pid) / 'exe').stat()
    except OSError:
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def capture_resources(pid, output, seconds, interval, proc=Path('/proc')):
    """Collect aligned process-tree PSS, DRM counters and host pressure."""
    initial = process_stat(pid, proc)
    if initial is None:
        raise ValueError('engine PID is not readable or no longer running')
    identity = initial[0]
    boot_fingerprint = linux_boot_fingerprint(proc)
    executable = linux_executable_signature(pid, proc) if boot_fingerprint else None
    executable_fingerprint = None
    if executable is not None:
        executable_fingerprint = hashlib.sha256(repr((boot_fingerprint, executable)).encode('ascii')).hexdigest()
    ticks_per_second = os.sysconf('SC_CLK_TCK')
    started = time.monotonic()
    count = 0
    with output.open('x') as stream:
        while (stat := process_stat(pid, proc)) is not None and stat[0] == identity:
            begin = time.monotonic()
            if begin - started >= seconds:
                break
            monotonic_ns = time.clock_gettime_ns(time.CLOCK_MONOTONIC)
            cpu_start_ns = time.process_time_ns()
            pids = descendants(pid, proc)
            memory = sample(pid, proc, pids=pids)
            gpu = gpu_sample(pid, proc, pids=pids)
            try:
                host_swap = swap_context(proc)['devices']
            except (OSError, ValueError):
                host_swap = None  # unavailable is not evidence of disabled swap
            if (after := process_stat(pid, proc)) is None or after[0] != identity:
                break  # Never keep a row that spans exit or PID reuse.
            current_executable = linux_executable_signature(pid, proc) if executable else None
            if current_executable is not None and current_executable != executable:
                raise ValueError('engine executable changed during capture; start capture after engine launch')
            sample_cpu_ns = time.process_time_ns() - cpu_start_ns
            read_end_ns = time.clock_gettime_ns(time.CLOCK_MONOTONIC)
            row = dict(elapsed_s=round(begin-started, 3), sample_ms=round((read_end_ns-monotonic_ns)/1e6, 3),
                       monotonic_ns=monotonic_ns, sample_end_monotonic_ns=read_end_ns,
                       sample_cpu_ns=sample_cpu_ns,
                       sampler_sleep_s=interval, memory=memory, gpu=gpu, host_swap=host_swap,
                       linux_boot_fingerprint=boot_fingerprint,
                       linux_executable_fingerprint=executable_fingerprint if current_executable else None,
                       engine_cpu=dict(pid=pid, start_ticks=identity, ticks=stat[1] + stat[2],
                                       user_ticks=stat[1], system_ticks=stat[2],
                                       ticks_per_second=ticks_per_second),
                       engine_page_faults=dict(minor=stat[3], major=stat[4]))
            stream.write(json.dumps(row) + '\n')
            stream.flush()
            count += 1
            left = started + seconds - time.monotonic()
            if left <= 0:
                break
            time.sleep(min(interval, left))
    if not count:
        raise ValueError('no resource samples collected')
    return count


FRAME_BUDGETS_MS = {'60fps': 1000 / 60, '30fps': 1000 / 30, '100ms': 100.0}


FRAME_BUDGET_TIME_FIELDS = ('over_budget_excess_ms', 'longest_slow_span_ms')


def frame_budget_streaks(values):
    """Count slow intervals and measure accumulated excess and contiguous slow time."""
    result = {}
    for label, budget in FRAME_BUDGETS_MS.items():
        count = streak = longest = 0
        excess_ms = span_ms = longest_span_ms = 0.0
        for duration in values:  # presentation order, not the percentile sort
            if duration > budget:
                count += 1
                streak += 1
                longest = max(longest, streak)
                excess_ms += duration - budget
                span_ms += duration
                longest_span_ms = max(longest_span_ms, span_ms)
            else:
                streak = 0
                span_ms = 0.0
        result[label] = dict(over_budget=count, longest_streak=longest,
                             over_budget_excess_ms=excess_ms, longest_slow_span_ms=longest_span_ms)
    return result

def frame_stats(values):
    if not values or any(not math.isfinite(x) or x <= 0 for x in values):
        raise ValueError('frame durations must be positive finite milliseconds')
    n = len(values)
    ordered = sorted(values)
    slowest = ordered[-math.ceil(n * .01):]
    # Nearest-rank frame duration percentiles, not per-second FPS samples.
    return dict(frames=n, mean_fps=1000 / statistics.mean(values),
                low_1pct_fps=1000 / statistics.mean(slowest),
                p95_ms=ordered[math.ceil(n * .95)-1],
                p99_ms=ordered[math.ceil(n * .99)-1],
                worst_ms=ordered[-1], over_200ms=sum(x > 200 for x in values),
                frame_budget_streaks=frame_budget_streaks(values))


def present_counter(row, key, path):
    raw = row.get(key)
    if not raw or not raw.isascii() or not raw.isdecimal():
        raise ValueError(f'{path}: missing or invalid {key}')
    return int(raw)


def present_stats(path, first, last, *, clock=False, inside_markers=False, clock_stamps=None):
    """Analyse an explicitly selected contiguous renderer frame range.

    These are native queue-present return intervals, not scanout timestamps.
    Reject gaps: missing samples may hide failed presents or frame generation.
    For marker-aligned reports, the first row anchors the window but its
    duration began before it; validate its counters without using that duration.
    """
    if first < 0 or last < first:
        raise ValueError('invalid inclusive frame range')
    if inside_markers and first == last:
        raise ValueError('need at least two frames to measure intervals inside the selected markers')
    values = []
    peak_used = 0
    capacity = None
    overflow_start = overflow_end = None
    monotonic_first = monotonic_last = pid = None
    expected = first
    texture_batch_mib = None
    with path.open(newline='') as f:
        reader = csv.DictReader(f)
        columns = reader.fieldnames or ()
        if len(set(columns)) != len(columns) or '' in columns:
            raise ValueError(f'{path}: duplicate or empty present column')
        tracks_texture_batch = 'texture_batch_mib' in columns
        batch_counters = ('texture_batch_splits', 'texture_batch_oversized')
        deferral_counters = ('texture_prefetch_deferred_bursts', 'texture_deferred_skipped_draws')
        tracks_deferrals = any(key in columns for key in deferral_counters)
        if tracks_deferrals and not all(key in columns for key in deferral_counters):
            raise ValueError(f'{path}: incomplete texture deferral columns')
        counters = {key: None for key in batch_counters + deferral_counters if key in columns}
        if any(key in counters for key in batch_counters) and not tracks_texture_batch:
            raise ValueError(f'{path}: texture batch counters require texture_batch_mib')
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f'{path}: wrong number of fields in present row {reader.line_num}')
            frame = int(row['frame'])
            if frame < first:
                continue
            if frame > last:
                break
            if frame != expected:
                raise ValueError(f'non-contiguous native frame range: expected {expected}, got {frame}')
            expected += 1
            interval_ms = None
            if not inside_markers or frame != first:
                interval_ms = float(row['interval_ms'])
            if tracks_texture_batch:
                batch = present_counter(row, 'texture_batch_mib', path)
                if not 0 <= batch <= 512:
                    raise ValueError(f'{path}: texture_batch_mib is outside 0–512')
                if texture_batch_mib is None:
                    texture_batch_mib = batch
                elif batch != texture_batch_mib:
                    raise ValueError(f'{path}: texture_batch_mib changed during the selected range')
            for key, span in counters.items():
                value = present_counter(row, key, path)
                if texture_batch_mib == 0 and key in batch_counters and value:
                    raise ValueError(f'{path}: {key} must be zero with the texture target off')
                if span is None:
                    counters[key] = (value, value)
                else:
                    start, previous = span
                    if value < previous:
                        raise ValueError(f'{path}: {key} reset during the selected range')
                    counters[key] = (start, value)
            if clock or inside_markers or clock_stamps is not None:
                stamp = int(row.get('monotonic_ns') or '0')
                frame_pid = int(row.get('pid') or '0')
                if stamp <= 0 or frame_pid <= 0:
                    raise ValueError('present log has no Linux monotonic timestamp or PID')
                if monotonic_first is None:
                    monotonic_first, pid = stamp, frame_pid
                elif stamp <= monotonic_last or pid != frame_pid:
                    raise ValueError('present timestamp reset or process changed')
                elif interval_ms is not None:
                    clock_interval_ms = (stamp - monotonic_last) / 1_000_000
                    if not math.isfinite(interval_ms) or interval_ms <= 0:
                        raise ValueError('frame durations must be positive finite milliseconds')
                    if abs(clock_interval_ms - interval_ms) > PRESENT_CLOCK_SKEW_MS:
                        raise ValueError(f'{path}: present interval disagrees with Linux monotonic clock '
                                         f'at frame {frame}')
                    if inside_markers:
                        interval_ms = clock_interval_ms
                monotonic_last = stamp
                if clock_stamps is not None:
                    clock_stamps.append(stamp)
            if interval_ms is not None:
                values.append(interval_ms)
            used = int(row['ring_used_bytes'])
            cap = int(row['ring_capacity_bytes'])
            overflow = int(row['ring_overflows'])
            if not 0 <= used <= cap or cap <= 0 or overflow < 0:
                raise ValueError('invalid upload-ring counters')
            if capacity is None:
                capacity = cap
                overflow_start = overflow
            if capacity != cap or (overflow_end is not None and overflow < overflow_end):
                raise ValueError('upload-ring counters changed or reset during range')
            peak_used = max(peak_used, used)
            overflow_end = overflow
    if expected != last + 1:
        raise ValueError(f'incomplete native frame range: ended before {last}')
    result = dict(**frame_stats(values), first_frame=first, last_frame=last,
                  peak_ring_used_bytes=peak_used, ring_capacity_bytes=capacity,
                  ring_overflows_at_first_frame=overflow_start,
                  additional_ring_overflows=overflow_end - overflow_start)
    if tracks_texture_batch:
        result['texture_batch_mib'] = texture_batch_mib
    def counter_delta(key):
        start, end = counters[key]
        return dict(at_first_frame=start, additional=end-start)

    if any(key in counters for key in batch_counters):
        result['texture_batch_activity'] = {key.removeprefix('texture_batch_'): counter_delta(key)
                                            for key in batch_counters if key in counters}
    if tracks_deferrals:
        result['texture_deferral'] = {label: counter_delta(key)
                                     for label, key in zip(('prefetch_bursts', 'skipped_draws'), deferral_counters)}
    if inside_markers:
        result.update(selected_frame_count=last - first + 1, interval_scope='between_selected_markers')
    if clock:
        result.update(first_monotonic_ns=monotonic_first, last_monotonic_ns=monotonic_last, pid=pid)
    return result


def compare_runs(baseline, candidate):
    """Conservative comparison of independent, matched native-present summaries.

    Non-overlap is a screening rule, not statistical significance or M3 certification.
    Course, engine settings, clock speed, cache state and image fidelity must be checked separately.
    """
    if len(baseline) < 3 or len(candidate) < 3:
        raise ValueError('at least three independent repetitions per configuration required')
    runs = baseline + candidate
    percentile_keys = ('p95_ms', 'p99_ms')
    has_percentiles = any(key in run for run in runs for key in percentile_keys)
    duration_keys = percentile_keys + ('worst_ms',) if has_percentiles else ('worst_ms',)

    def valid(run):
        for key in ('mean_fps', 'low_1pct_fps') + duration_keys:
            if key not in run:
                raise ValueError(f'missing {key}; regenerate all summaries with the same metrics version')
            value = run[key]
            if type(value) not in (float, int) or not math.isfinite(value) or value <= 0:
                raise ValueError(f'invalid {key}')
        for key in ('frames', 'over_200ms', 'additional_ring_overflows', 'ring_overflows_at_first_frame'):
            value = run[key]
            if type(value) is not int or value < 0:
                raise ValueError(f'invalid {key}')
        if not run['frames'] or run['over_200ms'] > run['frames']:
            raise ValueError('invalid frame counts')
        budgets = run.get('frame_budget_streaks')
        if budgets is not None:
            if not isinstance(budgets, dict) or budgets.keys() != FRAME_BUDGETS_MS.keys():
                raise ValueError('invalid frame budget labels')
            for label, item in budgets.items():
                if not isinstance(item, dict):
                    raise ValueError('invalid frame budget streak')
                total, longest = item.get('over_budget'), item.get('longest_streak')
                if (type(total) is not int or type(longest) is not int or
                        not 0 <= longest <= total <= run['frames'] or bool(total) != bool(longest) or
                        (total and longest * (run['frames'] - total + 1) < total)):
                    raise ValueError('invalid frame budget streak')
                if any(key in item for key in FRAME_BUDGET_TIME_FIELDS):
                    excess, span = (item.get(key) for key in FRAME_BUDGET_TIME_FIELDS)
                    if (any(type(value) not in (int, float) or not 0 <= value < math.inf
                            for value in (excess, span)) or
                            (total and (excess <= 0 or span <= FRAME_BUDGETS_MS[label])) or
                            (not total and (excess != 0 or span != 0))):
                        raise ValueError('invalid frame budget timing')
        if run['additional_ring_overflows'] or run['ring_overflows_at_first_frame']:
            raise ValueError('ring overflow: visual fidelity is not established')
        if has_percentiles and not run['p95_ms'] <= run['p99_ms'] <= run['worst_ms']:
            raise ValueError('invalid frame duration percentile ordering')
    for run in runs:
        valid(run)
    report = {}
    directions = [('mean_fps', True), ('low_1pct_fps', True)]
    directions.extend((key, False) for key in duration_keys)
    for key, higher in directions:
        a = [r[key] for r in baseline]
        b = [r[key] for r in candidate]
        ma, mb = statistics.median(a), statistics.median(b)
        better = min(b) > max(a) if higher else max(b) < min(a)
        worse = max(b) < min(a) if higher else min(b) > max(a)
        report[key] = {'baseline': a, 'candidate': b, 'baseline_median': ma,
                       'candidate_median': mb, 'delta_percent': 100 * (mb - ma) / ma,
                       'screen': 'improved' if better else 'regressed' if worse else 'overlap'}
    def streaks(run):
        budgets = run.get('frame_budget_streaks')
        if budgets is None:
            return None  # older summaries did not record the interval order
        return {label: dict(item, **{key: item.get(key) for key in FRAME_BUDGET_TIME_FIELDS},
                            over_budget_pct=100 * item['over_budget'] / run['frames'])
                for label, item in budgets.items()}

    return {'metrics': report, 'baseline_stalls': [r['over_200ms'] for r in baseline],
            'candidate_stalls': [r['over_200ms'] for r in candidate],
            'frame_budget_streaks': {'thresholds_ms': FRAME_BUDGETS_MS,
                                     'baseline': [streaks(r) for r in baseline],
                                     'candidate': [streaks(r) for r in candidate]},
            'm3_certified': False, 'note': 'Queue pacing only; verify matched conditions, clock and fidelity separately.'}


def drm_client(row, driver, device):
    """Select one engine-owned DRM client without summing duplicate descriptors."""
    pid = row['engine_cpu']['pid']
    clients = [client for client in row['gpu']['clients']
               if client['driver'] == driver and (device is None or client['device'] == device)
               and any(owner['pid'] == pid for owner in client['owners'])]
    if len(clients) != 1:
        raise ValueError(f'expected one engine-owned {driver} DRM client; found {len(clients)}')
    return clients[0]


def drm_memory_value(counters, counter):
    if not counter.startswith(('drm-total-', 'drm-resident-', 'drm-active-',
                               'drm-shared-', 'drm-purgeable-', 'drm-memory-')):
        raise ValueError('select a DRM memory counter, such as drm-resident-memory')
    raw = counters.get(counter)
    if not isinstance(raw, str):
        raise ValueError(f'DRM client did not report {counter}')
    parts = raw.split()
    units = {'KiB': 1024, 'MiB': 1024**2}
    if len(parts) not in (1, 2) or not parts[0].isascii() or not parts[0].isdigit() \
            or (len(parts) == 2 and parts[1] not in units):
        raise ValueError(f'invalid units or value for {counter}')
    return int(parts[0]) * (units[parts[1]] if len(parts) == 2 else 1)


def drm_engine_value(counters, counter):
    prefix = 'drm-engine-'
    name = counter.removeprefix(prefix)
    if (not counter.startswith(prefix) or not name or name.startswith('capacity-') or
            any(c.isspace() for c in name)):
        raise ValueError('select a DRM engine time counter, such as drm-engine-render')
    raw = counters.get(counter)
    if not isinstance(raw, str):
        raise ValueError(f'DRM client did not report {counter}')
    parts = raw.split()
    capacity_key = f'{prefix}capacity-{name}'
    capacity = counters.get(capacity_key, '1')
    if len(parts) != 2 or parts[1] != 'ns' or not all(
            isinstance(v, str) and v.isascii() and v.isdigit() for v in (parts[0], capacity)):
        raise ValueError(f'invalid nanoseconds or capacity for {counter}')
    busy, count = int(parts[0]), int(capacity)
    if not count:
        raise ValueError(f'invalid zero capacity for {counter}')
    return busy, count


# System-wide CPU 'full' is undefined, even when Linux reports a zero for it.
HOST_PSI = {'memory': ('some', 'full'), 'cpu': ('some',), 'io': ('some', 'full')}


def pressure_totals(row, resource, counters):
    """Read optional system-wide Linux PSI totals (microseconds), not rolling averages."""
    gpu = row.get('gpu')
    pressure = gpu.get('system_pressure') if isinstance(gpu, dict) else None
    raw = pressure.get(resource) if isinstance(pressure, dict) else None
    if not isinstance(raw, str):
        return None
    totals = {}
    for line in raw.splitlines():
        fields = line.split()
        if not fields or fields[0] not in counters:
            continue
        key = fields[0]
        values = [field.removeprefix('total=') for field in fields[1:] if field.startswith('total=')]
        if (key in totals or len(values) != 1 or not values[0].isascii() or
                not values[0].isdigit() or len(values[0]) > 20):
            return None
        totals[key] = int(values[0])
    if len(totals) == len(counters):
        return tuple(totals[key] for key in counters)
    return None


def host_swap_reading(devices):
    """Return a path-free configuration and a complete per-sample zram total."""
    if devices is None:
        return None, None
    if not isinstance(devices, list):
        raise ValueError('invalid host swap configuration')
    config, allocations = [], []
    for entry in devices:
        if not isinstance(entry, dict):
            raise ValueError('invalid host swap configuration')
        kind, size, priority, name, allocated = (entry.get(key) for key in (
            'type', 'size_kib', 'priority', 'zram_device', 'zram_allocated_bytes'))
        if (kind not in ('file', 'partition') or type(size) is not int or size < 0 or
                type(priority) is not int or
                (name is not None and (not isinstance(name, str) or
                                       not re.fullmatch(r'zram[0-9]+', name) or kind != 'partition')) or
                (allocated is not None and (name is None or type(allocated) is not int or allocated < 0))):
            raise ValueError('invalid host swap configuration')
        config.append((kind, size, priority, name or ''))
        if name is not None:
            allocations.append(allocated)
    total = sum(allocations) if allocations and None not in allocations else None
    return tuple(sorted(config)), total


def unique_telemetry_fields(fields):
    row = {}
    for name, value in fields:
        if name in row:
            raise ValueError(f'duplicate resource field: {name}')
        row[name] = value
    return row


def resource_stats(path, start, end, max_gap, *, cpu=False, frame_clock=None, drm=None, drm_engine=None, session_out=None):
    """Summarize complete resource samples within a matched capture window."""
    if not all(map(math.isfinite, (start, end, max_gap))) or not (0 <= start < end and max_gap > 0):
        raise ValueError('invalid capture window or maximum gap')
    pss, swap, available, sample_ms, sample_cpu_ns = [], [], [], [], []
    components_peak = dict.fromkeys(PSS_KINDS, 0)
    composition_at_peak = None
    peak_pss_for_composition = -1
    sample_gaps = []
    sleep_gap_excess_ms = []
    last_complete_read_end = None
    sample_starts = boundary_samples_skipped = 0
    boundary_reads = boundary_overlap_ns = boundary_peak_ns = 0
    exact_capture = False
    sleeps = set()
    missing_sleep = False
    previous, covered_until = None, start
    prior_read_end = None
    cpu_identity = captured_engine = None
    first_cpu = last_cpu = None
    first_cpu_stamp = last_cpu_stamp = None
    first_cpu_modes = last_cpu_modes = None
    have_cpu_modes = True
    first_faults = last_faults = None
    have_faults = True
    first_swap_io = last_swap_io = None
    first_psi, last_psi = {}, {}
    unavailable_psi = set()
    swap_keys = ('pswpin_pages', 'pswpout_pages')
    swap_io_samples = 0
    swap_config = None
    swap_config_samples = 0
    boot_fingerprint = None
    boot_samples = 0
    executable_fingerprint = None
    executable_samples = 0
    zram_samples = []
    drm_identity = None
    drm_bytes = []
    if drm and drm_engine and drm[:2] != drm_engine[:2]:
        raise ValueError('DRM memory and engine counters must select the same client')
    drm_selector = drm or drm_engine
    first_busy = max_busy = busy_capacity = first_busy_t = last_busy_t = None
    busy_dips = 0
    with path.open() as stream:
        for line_number, line in enumerate(stream, 1):
            try:
                row = json.loads(line, object_pairs_hook=unique_telemetry_fields)
                if not isinstance(row, dict):
                    raise ValueError('expected resource sample object')
                exact_read = 'sample_end_monotonic_ns' in row
                stamp = row.get('monotonic_ns')
                read_end = row.get('sample_end_monotonic_ns')
                if line_number == 1:
                    exact_capture = exact_read
                elif exact_read != exact_capture:
                    raise ValueError('exact resource read timing changes within the capture')
                if exact_read:
                    if (type(stamp) is not int or type(read_end) is not int
                            or not 0 < stamp <= read_end <= (1 << 63) - 1):
                        raise ValueError('invalid exact resource read timing')
                    if prior_read_end is not None and stamp < prior_read_end:
                        raise ValueError('overlapping resource read intervals')
                    prior_read_end = read_end
                if frame_clock is None:
                    t = row['elapsed_s']
                    if type(t) not in (int, float) or not math.isfinite(t) or t < 0:
                        raise ValueError('invalid elapsed_s')
                else:
                    pid, origin, finish = frame_clock
                    if type(stamp) is not int or stamp <= 0:
                        raise ValueError('resource log has no Linux monotonic timestamp')
                    if row['engine_cpu']['pid'] != pid:
                        raise ValueError('present log and resource capture have different engine PIDs')
                    t = (stamp - origin) / 1_000_000_000
                    if exact_read and (stamp < origin or read_end > finish):
                        overlap = min(read_end, finish) - max(stamp, origin)
                        if overlap > 0:
                            boundary_reads += 1
                            boundary_overlap_ns += overlap
                            boundary_peak_ns = max(boundary_peak_ns, overlap)
                if previous is not None and t <= previous:
                    raise ValueError('timestamps must be strictly increasing')
                previous = t
                if session_out is not None:
                    stat = row.get('engine_cpu')
                    identity = None if stat is None else (stat['pid'], stat['start_ticks'])
                    if identity is not None and (
                        any(type(value) is not int or value < 0 for value in identity) or not identity[0]
                    ):
                        raise ValueError('invalid engine session identity')
                    if line_number > 1 and identity != captured_engine:
                        raise ValueError('engine session changed or is missing within the capture')
                    captured_engine = identity
                if 'sampler_sleep_s' in row:
                    sleep = row['sampler_sleep_s']
                    if type(sleep) not in (int, float) or not 0 < sleep <= sys.float_info.max:
                        raise ValueError('invalid sampler sleep interval')
                    sleeps.add(sleep)
                    if len(sleeps) > 1:
                        raise ValueError('sampler sleep interval changes within the capture')
                else:
                    missing_sleep = True
                if not start <= t < end:
                    continue
                sample_starts += 1
                if 'sample_cpu_ns' in row:
                    cpu_ns = row['sample_cpu_ns']
                    if type(cpu_ns) is not int or not 0 <= cpu_ns <= (1 << 63) - 1:
                        raise ValueError('invalid sampler CPU duration')
                    sample_cpu_ns.append(cpu_ns)
                if exact_read or 'sample_ms' in row:
                    cost = (read_end - stamp) / 1e6 if exact_read else row['sample_ms']
                    if type(cost) not in (int, float) or not math.isfinite(cost) or cost < 0:
                        raise ValueError('invalid sampler duration')
                    # Include straddling reads in the overhead gate, but never
                    # in the resource totals. Frame-aligned captures with exact
                    # endpoints do not need a tolerance for rounded legacy costs.
                    sample_ms.append(cost)
                    straddles = (read_end > finish if exact_read and frame_clock is not None
                                 else t + cost / 1000 > end + 1e-9)
                    if straddles:
                        boundary_samples_skipped += 1
                        continue
                if t - covered_until > max_gap:
                    raise ValueError('gap in capture window')
                if pss:
                    sample_gaps.append(t - covered_until)
                if exact_read and 'sampler_sleep_s' in row:
                    if last_complete_read_end is not None:
                        # Relative sleeping: remove the previous read duration
                        # and requested sleep, not a fixed-grid slot estimate.
                        sleep_gap_excess_ms.append(
                            ((stamp - last_complete_read_end) / 1e9 - sleep) * 1000)
                    last_complete_read_end = read_end
                boot = row.get('linux_boot_fingerprint')
                if boot is not None:
                    if not isinstance(boot, str) or not re.fullmatch(r'[0-9a-f]{64}', boot):
                        raise ValueError('invalid Linux boot fingerprint')
                    if boot_fingerprint is not None and boot != boot_fingerprint:
                        raise ValueError('Linux boot differs within the capture window')
                    boot_fingerprint = boot
                    boot_samples += 1
                executable = row.get('linux_executable_fingerprint')
                if executable is not None:
                    if not isinstance(executable, str) or not re.fullmatch(r'[0-9a-f]{64}', executable):
                        raise ValueError('invalid Linux executable fingerprint')
                    if executable_fingerprint is not None and executable != executable_fingerprint:
                        raise ValueError('Linux executable differs within the capture window')
                    executable_fingerprint = executable
                    executable_samples += 1
                config, zram = host_swap_reading(row.get('host_swap'))
                if config is not None:
                    if swap_config is not None and config != swap_config:
                        raise ValueError('host swap configuration changes inside the capture window')
                    swap_config = config
                    swap_config_samples += 1
                if zram is not None:
                    zram_samples.append(zram)
                memory = row['memory']
                keys = ('processes', 'missing', 'pss_kib', 'swap_pss_kib', 'mem_available_kib')
                if any(type(memory[k]) is not int or memory[k] < 0 for k in keys):
                    raise ValueError('invalid memory counters')
                if memory['missing'] or not memory['processes']:
                    raise ValueError('capture contains incomplete process memory')
                pss.append(memory['pss_kib'])
                if components_peak is not None:
                    parts = memory.get('pss_components_kib')
                    if (not isinstance(parts, dict) or parts.keys() != PSS_KINDS.keys() or
                            any(type(value) is not int or not 0 <= value <= pss[-1]
                                for value in parts.values())):
                        # Optional in Linux and unavailable in older captures.
                        components_peak = None
                    else:
                        for kind, value in parts.items():
                            components_peak[kind] = max(components_peak[kind], value)
                        if pss[-1] > peak_pss_for_composition:
                            peak_pss_for_composition = pss[-1]
                            composition_at_peak = parts
                swap.append(memory['swap_pss_kib'])
                available.append(memory['mem_available_kib'])
                # These /proc/vmstat counters describe activity on the whole
                # host. SwapPss above describes occupancy for the process tree.
                if any(k in memory for k in swap_keys):
                    pages = tuple(memory.get(k) for k in swap_keys)
                    if any(type(v) is not int or v < 0 for v in pages):
                        raise ValueError('invalid host swap I/O counters')
                    if last_swap_io and any(v < old for v, old in zip(pages, last_swap_io[1])):
                        raise ValueError('host swap I/O counters reset')
                    if first_swap_io is None:
                        first_swap_io = (t, pages)
                    last_swap_io = (t, pages)
                    swap_io_samples += 1
                for resource, counters in HOST_PSI.items():
                    if resource in unavailable_psi:
                        continue
                    psi = pressure_totals(row, resource, counters)
                    previous_psi = last_psi.get(resource)
                    if psi is None or (previous_psi and any(v < prev for v, prev in zip(psi, previous_psi[1]))):
                        # Optional host context must not invalidate the core
                        # benchmark or unrelated counters.
                        unavailable_psi.add(resource)
                        continue
                    if previous_psi is None:
                        first_psi[resource] = (t, psi)
                    last_psi[resource] = (t, psi)
                if cpu:
                    if 'engine_cpu' not in row:
                        raise ValueError('no engine CPU samples; recapture with the current sampler')
                    stat = row['engine_cpu']
                    process = (stat['pid'], stat['start_ticks'], stat['ticks_per_second'])
                    ticks = stat['ticks']
                    if any(type(value) is not int or value < 0 for value in (*process, ticks)) \
                            or not process[0] or not process[2]:
                        raise ValueError('invalid engine CPU counters')
                    if cpu_identity is None:
                        cpu_identity, first_cpu = process, (t, ticks)
                        if frame_clock is not None:
                            first_cpu_stamp = stamp
                    elif cpu_identity != process or ticks < last_cpu[1]:
                        raise ValueError('engine CPU counters reset or process changed')
                    last_cpu = (t, ticks)
                    if frame_clock is not None:
                        last_cpu_stamp = stamp
                    if have_cpu_modes:
                        modes = (stat.get('user_ticks'), stat.get('system_ticks'))
                        if (any(type(n) is not int or n < 0 for n in modes)
                                or sum(modes) != ticks
                                or (last_cpu_modes is not None and
                                    any(n < prev for n, prev in zip(modes, last_cpu_modes)))):
                            # Legacy or inconsistent split; aggregate CPU still works.
                            have_cpu_modes = False
                        else:
                            if first_cpu_modes is None:
                                first_cpu_modes = modes
                            last_cpu_modes = modes
                    if have_faults:
                        counters = row.get('engine_page_faults')
                        faults = tuple(counters.get(k) for k in ('minor', 'major')) if isinstance(counters, dict) else ()
                        if (not faults or any(type(n) is not int or n < 0 for n in faults)
                                or (last_faults is not None and
                                    any(n < prev for n, prev in zip(faults, last_faults)))):
                            have_faults = False
                        else:
                            if first_faults is None:
                                first_faults = faults
                            last_faults = faults
                if drm_selector is not None:
                    client = drm_client(row, *drm_selector[:2])
                    identity = (client['device'], client['client_id'])
                    if drm_identity is None:
                        drm_identity = identity
                    elif drm_identity != identity:
                        raise ValueError('DRM client changed inside the frame window')
                    counters = client['counters']
                    if drm is not None:
                        drm_bytes.append(drm_memory_value(counters, drm[2]))
                    if drm_engine is not None:
                        busy, capacity = drm_engine_value(counters, drm_engine[2])
                        if first_busy is None:
                            first_busy = max_busy = busy
                            busy_capacity, first_busy_t = capacity, t
                        elif capacity != busy_capacity:
                            raise ValueError('DRM engine capacity changed inside the frame window')
                        if busy < max_busy:
                            # DRM allows transient lower reads; keep the highest
                            # value observed until the driver catches up.
                            busy_dips += 1
                        max_busy = max(max_busy, busy)
                        last_busy_t = t
                covered_until = t
            except (TypeError, ValueError, KeyError) as exc:
                raise ValueError(f'{path}:{line_number}: {exc}') from exc
    if len(pss) < 3 or end - covered_until > max_gap:
        raise ValueError(f'{path}: insufficient samples or incomplete capture window')
    result = dict(samples=len(pss), boundary_samples_skipped=boundary_samples_skipped,
                  median_pss_kib=statistics.median(pss), peak_pss_kib=max(pss),
                  peak_swap_pss_kib=max(swap), min_host_available_kib=min(available))
    result['boundary_read_overhead'] = (
        dict(samples=boundary_reads, overlap_ms=boundary_overlap_ns / 1e6,
             max_overlap_ms=boundary_peak_ns / 1e6)
        if exact_capture and frame_clock is not None else None)
    result['pss_composition'] = None
    if components_peak is not None:
        result['pss_composition'] = dict(at_total_peak_kib=composition_at_peak,
                                         component_peaks_kib=components_peak)
    result['host_swap'] = dict(
        configuration=swap_config,
        configuration_samples=swap_config_samples,
        zram_allocation_samples=len(zram_samples),
        peak_zram_allocated_bytes=max(zram_samples, default=None))
    result['host_swap_io'] = None  # legacy/partial capture, not zero activity
    if swap_io_samples == len(pss):
        start_t, (first_in, first_out) = first_swap_io
        end_t, (last_in, last_out) = last_swap_io
        result['host_swap_io'] = dict(in_pages=last_in - first_in, out_pages=last_out - first_out,
                                      sampled_s=end_t - start_t)
    for resource, counters in HOST_PSI.items():
        field = f'host_{resource}_pressure'
        result[field] = None  # not the same as observing zero stalls
        if resource not in unavailable_psi:
            start_t, first = first_psi[resource]
            end_t, last = last_psi[resource]
            result[field] = {f'{key}_ms': (final - initial) / 1000
                             for key, initial, final in zip(counters, first, last)}
            result[field]['sampled_s'] = end_t - start_t
    if sleeps and missing_sleep:
        raise ValueError(f'{path}: incomplete sampler sleep metadata within the capture')
    if session_out is not None:
        session_out.append((boot_fingerprint, *captured_engine)
                           if captured_engine is not None and boot_samples == len(pss) else None)
    result['linux_boot'] = dict(fingerprint=boot_fingerprint, samples=boot_samples,
                                complete=boot_samples == len(pss))
    result['linux_executable'] = dict(fingerprint=executable_fingerprint, samples=executable_samples,
                                      complete=executable_samples == len(pss))
    result['sampling_cadence'] = dict(requested_sleep_s=next(iter(sleeps), None),
                                      observed_median_gap_s=statistics.median(sample_gaps),
                                      observed_max_gap_s=max(sample_gaps))
    result['sampling_sleep_excess'] = None
    if sleep_gap_excess_ms:
        ranked = sorted(sleep_gap_excess_ms)
        result['sampling_sleep_excess'] = dict(intervals=len(ranked),
                                               median_ms=statistics.median(ranked),
                                               p95_ms=ranked[math.ceil(.95 * len(ranked)) - 1],
                                               max_ms=ranked[-1])
    if len(sample_ms) == sample_starts:
        ranked = sorted(sample_ms)
        result['sampler'] = dict(median_ms=statistics.median(ranked),
                                 p95_ms=ranked[math.ceil(.95 * len(ranked)) - 1],
                                 max_ms=ranked[-1])
    else:
        result['sampler'] = None  # legacy/partial capture, not zero overhead
    result['sampler_cpu'] = None
    if len(sample_cpu_ns) == sample_starts:
        ranked = sorted(sample_cpu_ns)
        result['sampler_cpu'] = dict(samples=sample_starts,
                                     median_ms=statistics.median(ranked) / 1_000_000,
                                     p95_ms=ranked[math.ceil(.95 * len(ranked)) - 1] / 1_000_000,
                                     max_ms=ranked[-1] / 1_000_000,
                                     total_ms=sum(ranked) / 1_000_000)
    if cpu:
        span = last_cpu[0] - first_cpu[0]
        cpu_seconds = (last_cpu[1] - first_cpu[1]) / cpu_identity[2]
        result['engine_cpu_avg_cores'] = cpu_seconds / span
        if frame_clock is not None:
            result['engine_cpu_sampled_range_ns'] = [first_cpu_stamp, last_cpu_stamp]
            result['engine_cpu_sampled_ms'] = cpu_seconds * 1000
        result['engine_cpu_sampled_s'] = span
        result['engine_start_ticks'] = cpu_identity[1]
        result['engine_cpu_modes'] = None
        if have_cpu_modes:
            user, system = ((last - first) / cpu_identity[2] / span
                            for first, last in zip(first_cpu_modes, last_cpu_modes))
            result['engine_cpu_modes'] = dict(user_avg_cores=user, system_avg_cores=system)
        result['engine_page_faults'] = None
        if have_faults:
            result['engine_page_faults'] = dict(minor=last_faults[0] - first_faults[0],
                                                major=last_faults[1] - first_faults[1], sampled_s=span)
    if drm is not None:
        result['drm_memory'] = dict(driver=drm[0], device=drm_identity[0], client_id=drm_identity[1],
                                    counter=drm[2], median_bytes=statistics.median(drm_bytes),
                                    peak_bytes=max(drm_bytes))
    if drm_engine is not None:
        span = last_busy_t - first_busy_t
        delta = max_busy - first_busy
        result['drm_engine'] = dict(driver=drm_engine[0], device=drm_identity[0], client_id=drm_identity[1],
                                    counter=drm_engine[2], capacity=busy_capacity, busy_ns=delta,
                                    sampled_s=span, nonmonotonic_reads=busy_dips,
                                    avg_busy_pct_of_capacity=100 * delta / (1e9 * span * busy_capacity))
    return result


def timeline(present, resources, first, last, max_gap, *, drm=None, drm_engine=None, max_sampler_p95_ms=None):
    """Pair queue pacing and resources from one Linux process and capture."""
    stamps = []
    frames = present_stats(present, first, last, clock=True, inside_markers=True, clock_stamps=stamps)
    begin, end = frames['first_monotonic_ns'], frames['last_monotonic_ns']
    span = (end - begin) / 1_000_000_000
    if span <= 0:
        raise ValueError('need more than one frame and at least three resource samples in the selected window')
    # Sample intervals are much slower than individual presents. Do not label
    # samples as per-frame or infer values between observations.
    usage = resource_stats(resources, 0, span, max_gap, cpu=True, frame_clock=(frames['pid'], begin, end),
                           drm=drm, drm_engine=drm_engine)
    cpu_begin, cpu_end = usage['engine_cpu_sampled_range_ns']
    # Count completions, not estimated FPS times the sample span. An exact
    # start boundary is excluded; a completion at the end boundary counts.
    completions = bisect_right(stamps, cpu_end) - bisect_right(stamps, cpu_begin)
    usage['engine_cpu_per_present'] = dict(
        completed_intervals=completions, sampled_cpu_ms=usage['engine_cpu_sampled_ms'],
        sampled_window_share=usage['engine_cpu_sampled_s'] / span,
        cpu_ms_per_completion=usage['engine_cpu_sampled_ms'] / completions if completions else None)
    if max_sampler_p95_ms is not None:
        if not math.isfinite(max_sampler_p95_ms) or max_sampler_p95_ms <= 0:
            raise ValueError('maximum sampler p95 must be positive and finite')
        if usage['sampler'] is None:
            raise ValueError(f'{resources}: sampler durations are incomplete; recapture to apply the overhead limit')
        p95 = usage['sampler']['p95_ms']
        if p95 > max_sampler_p95_ms:
            raise ValueError(f'{resources}: sampler p95 {p95:g} ms exceeds {max_sampler_p95_ms:g} ms')
    return dict(present=frames, resources=usage, resource_window_s=span,
                note='Use logs from the same Linux run. Samples cover the interval after the first present, not individual frames. '
                     'Frame timings exclude the interval that ends at the first marker. '
                     'Sampler CPU and wall time are separate read costs, not measures of observer effect. '
                     'DRM engine busy is per client and selected engine, not whole-device load. '
                     'Host memory pressure is system-wide, not attributable to the game.')


def require_independent_files(paths):
    if len({(stat.st_dev, stat.st_ino) for stat in (p.stat() for p in paths)}) != len(paths):
        raise ValueError('duplicate capture files are not independent repetitions')


def resource_deltas(a, b, *, cpu, drm=False):
    metrics = {}
    keys = ('median_pss_kib', 'peak_pss_kib', 'peak_swap_pss_kib', 'min_host_available_kib')
    if cpu:
        keys += ('engine_cpu_avg_cores',)
    if drm:
        keys += ('drm_median_bytes', 'drm_peak_bytes')
    for key in keys:
        def value(run):
            return run['drm_memory'][key[4:]] if key.startswith('drm_') else run[key]
        left, right = [value(run) for run in a], [value(run) for run in b]
        headroom = key == 'min_host_available_kib'
        better = min(right) > max(left) if headroom else max(right) < min(left)
        worse = max(right) < min(left) if headroom else min(right) > max(left)
        delta = ('delta_cores' if key == 'engine_cpu_avg_cores' else
                 'delta_bytes' if key.startswith('drm_') else 'delta_kib')
        metrics[key] = dict(baseline=left, candidate=right,
                            screen='improved' if better else 'regressed' if worse else 'overlap')
        metrics[key][delta] = statistics.median(right) - statistics.median(left)
    return metrics


def comparable_sampling(left, right):
    boots = [run['linux_boot'] for run in left + right]
    known_boots = {boot['fingerprint'] for boot in boots if boot['fingerprint'] is not None}
    if len(known_boots) > 1:
        raise ValueError('Linux boot differs between runs; compare on the same host without rebooting')
    configs = {run['host_swap']['configuration'] for run in left + right
               if run['host_swap']['configuration'] is not None}
    if len(configs) > 1:
        raise ValueError('host swap configuration differs between runs; keep swap fixed')
    sleeps = {run['sampling_cadence']['requested_sleep_s'] for run in left + right}
    sleeps.discard(None)  # Existing captures did not record the sleep interval.
    if len(sleeps) > 1:
        raise ValueError('sampler sleep interval differs between runs; use the same --interval')
    # Matching --interval does not guarantee matching observations: collector
    # delays can make one side miss short residency peaks more often.
    gaps = [run['sampling_cadence']['observed_median_gap_s'] for run in left + right]
    lo, hi = min(gaps), max(gaps)
    if hi > 1.25 * lo and not math.isclose(hi, 1.25 * lo, rel_tol=1e-9, abs_tol=1e-9):
        raise ValueError('observed resource cadence differs by more than 25%; use comparable sampling')
    return dict(all_samples_matched=bool(known_boots) and all(boot['complete'] for boot in boots),
                runs_with_complete_metadata=sum(boot['complete'] for boot in boots),
                total_runs=len(boots))


def compare_resources(baseline, candidate, start, end, max_gap, *, cpu=False):
    if min(len(baseline), len(candidate)) < 3:
        raise ValueError('at least three independent repetitions per configuration required')
    paths = baseline + candidate
    require_independent_files(paths)
    sessions = []
    a = [resource_stats(path, start, end, max_gap, cpu=cpu, session_out=sessions) for path in baseline]
    b = [resource_stats(path, start, end, max_gap, cpu=cpu, session_out=sessions) for path in candidate]
    known = [session for session in sessions if session is not None]
    if len(set(known)) != len(known):
        raise ValueError('duplicate engine sessions are not independent repetitions')
    linux_boot = comparable_sampling(a, b)
    metrics = resource_deltas(a, b, cpu=cpu)
    result = dict(window_s=[start, end], max_gap_s=max_gap, linux_boot=linux_boot,
                  engine_sessions_checked=len(known), baseline_samples=[r['samples'] for r in a],
                  candidate_samples=[r['samples'] for r in b], metrics=metrics,
                  baseline_cadence=[r['sampling_cadence'] for r in a],
                  candidate_cadence=[r['sampling_cadence'] for r in b],
                  baseline_sampler_cpu=[r['sampler_cpu'] for r in a],
                  candidate_sampler_cpu=[r['sampler_cpu'] for r in b],
                  baseline_pss_composition=[r['pss_composition'] for r in a],
                  candidate_pss_composition=[r['pss_composition'] for r in b],
                  baseline_host_swap=[r['host_swap'] for r in a],
                  candidate_host_swap=[r['host_swap'] for r in b],
                  baseline_host_swap_io=[r['host_swap_io'] for r in a],
                  candidate_host_swap_io=[r['host_swap_io'] for r in b],
                  baseline_host_memory_pressure=[r['host_memory_pressure'] for r in a],
                  candidate_host_memory_pressure=[r['host_memory_pressure'] for r in b],
                  baseline_host_cpu_pressure=[r['host_cpu_pressure'] for r in a],
                  candidate_host_cpu_pressure=[r['host_cpu_pressure'] for r in b],
                  baseline_host_io_pressure=[r['host_io_pressure'] for r in a],
                  candidate_host_io_pressure=[r['host_io_pressure'] for r in b],
                  note='Match capture start, interval, game phase and host load; CPU excludes child processes. '
                       'Host pressure and swap I/O are context, not attributable to the game.')
    if cpu:
        result['baseline_cpu_sampled_s'] = [r['engine_cpu_sampled_s'] for r in a]
        result['candidate_cpu_sampled_s'] = [r['engine_cpu_sampled_s'] for r in b]
        result['baseline_cpu_modes'] = [r['engine_cpu_modes'] for r in a]
        result['candidate_cpu_modes'] = [r['engine_cpu_modes'] for r in b]
        result['baseline_engine_page_faults'] = [r['engine_page_faults'] for r in a]
        result['candidate_engine_page_faults'] = [r['engine_page_faults'] for r in b]
    return result


def compare_timeline(baseline, candidate, first, last, max_gap, *, drm=None, drm_engine=None, texture_batch_mib=None,
                     max_sampler_p95_ms=None):
    """Compare captures that share one native present range."""
    a = [(*pair, first, last) for pair in baseline]
    b = [(*pair, first, last) for pair in candidate]
    return dict(frame_range=[first, last], **compare_timeline_windows(
        a, b, max_gap, drm=drm, drm_engine=drm_engine, texture_batch_mib=texture_batch_mib,
        max_sampler_p95_ms=max_sampler_p95_ms))


def compare_timeline_windows(baseline, candidate, max_gap, *, drm=None, drm_engine=None, texture_batch_mib=None,
                             max_sampler_p95_ms=None):
    """Compare equivalent gameplay windows after the caller aligns replay markers."""
    if min(len(baseline), len(candidate)) < 3:
        raise ValueError('at least three independent repetitions per configuration required')
    require_independent_files([path for row in baseline + candidate for path in row[:2]])
    a = [timeline(*row, max_gap, drm=drm, drm_engine=drm_engine,
                  max_sampler_p95_ms=max_sampler_p95_ms) for row in baseline]
    b = [timeline(*row, max_gap, drm=drm, drm_engine=drm_engine,
                  max_sampler_p95_ms=max_sampler_p95_ms) for row in candidate]
    frames = [run['present'] for run in a + b]
    if texture_batch_mib is not None:
        if not 1 <= texture_batch_mib <= 512:
            raise ValueError('expected candidate texture batch target must be 1–512 MiB')
        for label, rows, runs, expected_batch in (('baseline', baseline, a, 0),
                                                  ('candidate', candidate, b, texture_batch_mib)):
            for row, run in zip(rows, runs):
                actual = run['present'].get('texture_batch_mib')
                if actual is None:
                    raise ValueError(f'{row[0]}: {label} capture has no texture_batch_mib; recapture with instrumented engine')
                if actual != expected_batch:
                    raise ValueError(f'{row[0]}: {label} expected texture_batch_mib={expected_batch}, got {actual}')
    identities = {(run['pid'], run['first_monotonic_ns'], run['last_monotonic_ns']) for run in frames}
    # A copied capture is not independent even when its selected frame windows
    # differ. All runs are expected to use the same host and boot.
    sessions = {(run['present']['pid'], run['resources']['engine_start_ticks']) for run in a + b}
    if len(identities) != len(frames) or len(sessions) != len(frames):
        raise ValueError('duplicate present windows or engine sessions are not independent repetitions')
    pacing = compare_runs(frames[:len(a)], frames[len(a):])
    left = [run['resources'] for run in a]
    right = [run['resources'] for run in b]
    linux_boot = comparable_sampling(left, right)
    executables = [run['linux_executable'] for run in left + right]
    known = {entry['fingerprint'] for entry in executables if entry['fingerprint'] is not None}
    if texture_batch_mib is not None and len(known) > 1:
        raise ValueError('Linux executable differs between runs; vary only the texture batch setting')
    same_executable = (len(known) == 1 and linux_boot['all_samples_matched']
                       and all(entry['complete'] for entry in executables))
    executable_match = dict(all_samples_matched=same_executable,
                            runs_with_complete_metadata=sum(entry['complete'] for entry in executables),
                            total_runs=len(executables), distinct_known_executables=len(known))
    if drm and len({run['drm_memory']['device'] for run in left + right}) != 1:
        raise ValueError('DRM device differs between runs; compare the same hardware')
    if drm_engine and len({(run['drm_engine']['device'], run['drm_engine']['capacity'])
                           for run in left + right}) != 1:
        raise ValueError('DRM engine device or capacity differs between runs')
    metadata = {}
    for label, runs in (('baseline', a), ('candidate', b)):
        metadata[label] = [dict(frame_range=[run['present']['first_frame'], run['present']['last_frame']],
                                frame_count=run['present']['selected_frame_count'],
                                pacing_interval_count=run['present']['frames'],
                                texture_batch_mib=run['present'].get('texture_batch_mib'),
                                texture_batch_activity=run['present'].get('texture_batch_activity'),
                                texture_deferral=run['present'].get('texture_deferral'),
                                resource_window_s=run['resource_window_s'],
                                resource_samples=run['resources']['samples'],
                                boundary_samples_skipped=run['resources']['boundary_samples_skipped'],
                                boundary_read_overhead=run['resources']['boundary_read_overhead'],
                                sampling_cadence=run['resources']['sampling_cadence'],
                                sampling_sleep_excess=run['resources']['sampling_sleep_excess'],
                                sampler=run['resources']['sampler'],
                                sampler_cpu=run['resources']['sampler_cpu'],
                                pss_composition=run['resources']['pss_composition'],
                                host_swap=run['resources']['host_swap'],
                                host_swap_io=run['resources']['host_swap_io'],
                                host_memory_pressure=run['resources']['host_memory_pressure'],
                                host_cpu_pressure=run['resources']['host_cpu_pressure'],
                                host_io_pressure=run['resources']['host_io_pressure'],
                                drm_engine=run['resources'].get('drm_engine'),
                                engine_cpu_sampled_s=run['resources']['engine_cpu_sampled_s'],
                                engine_cpu_modes=run['resources']['engine_cpu_modes'],
                                engine_cpu_per_present=run['resources']['engine_cpu_per_present'],
                                engine_page_faults=run['resources']['engine_page_faults'])
                           for run in runs]
    return dict(max_gap_s=max_gap, max_sampler_p95_ms=max_sampler_p95_ms, pacing=pacing,
                linux_boot=linux_boot, linux_executable=executable_match,
                resources=resource_deltas(left, right, cpu=True, drm=drm is not None), runs=metadata,
                drm_memory_counter=drm[2] if drm else None,
                drm_engine_counter=drm_engine[2] if drm_engine else None,
                note='Pacing intervals lie between the first and last selected markers. '
                     'Verify matching race markers, settings and fidelity. CPU excludes children. '
                     'Resource peaks are sampled; do not add DRM memory to PSS. '
                     'DRM engine busy is per client and selected engine, not whole-device load. '
                     'Host pressure and swap I/O are context, not attributable to the game.')


def timeline_args(command, *, common_range_required=True):
    command.add_argument('--first', type=int, required=common_range_required)
    command.add_argument('--last', type=int, required=common_range_required)
    command.add_argument('--max-gap', type=float, required=True)
    command.add_argument('--max-sampler-p95-ms', type=float, metavar='MS',
                         help='reject windows with missing sampler durations or p95 above MS')
    command.add_argument('--drm-driver', help='select one DRM client (e.g. i915)')
    command.add_argument('--drm-counter', help='exact reported memory field (e.g. drm-resident-memory)')
    command.add_argument('--drm-engine', help='exact reported engine time field (e.g. drm-engine-render)')
    command.add_argument('--drm-device', help='optional DRM PCI device address from the resource log')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='mode', required=True)
    for name, help_text in (
        ('memory', 'sample an existing Linux engine PID and its descendants'),
        ('gpu', 'sample per-client Linux DRM fdinfo and system PSI as JSONL'),
        ('resources', 'sample RAM, DRM and host pressure together as JSONL'),
    ):
        sampler = sub.add_parser(name, help=help_text)
        sampler.add_argument('pid', type=int)
        sampler.add_argument('output', type=Path)
        sampler.add_argument('--seconds', type=float, default=180)
        sampler.add_argument('--interval', type=float, default=1)
    frames = sub.add_parser('frames', help='one measured native frame duration in ms per line')
    frames.add_argument('input', type=Path)
    present = sub.add_parser('present', help='analyse contiguous native present CSV frame range')
    present.add_argument('input', type=Path)
    present.add_argument('--first', type=int, required=True)
    present.add_argument('--last', type=int, required=True)
    paired = sub.add_parser('timeline', help='align Linux resource samples with a native present range')
    paired.add_argument('present_csv', type=Path)
    paired.add_argument('resources_jsonl', type=Path)
    timeline_args(paired)
    timeline_cmp = sub.add_parser('compare-timeline', help='compare pacing and resources from repeated Linux captures')
    for flag in ('baseline', 'candidate'):
        timeline_cmp.add_argument(f'--{flag}', action='append', nargs=2, type=Path,
                                  metavar=('PRESENT_CSV', 'RESOURCES_JSONL'))
        timeline_cmp.add_argument(f'--{flag}-window', action='append', nargs=4,
                                  metavar=('PRESENT_CSV', 'RESOURCES_JSONL', 'FIRST', 'LAST'))
    timeline_args(timeline_cmp, common_range_required=False)
    timeline_cmp.add_argument('--expect-texture-batch-mib', type=int, metavar='MIB',
                              help='require a recorded target of 0 in baseline and MIB (1–512) in candidate')
    compare = sub.add_parser('compare', help='compare at least three independent present summaries per group')
    compare.add_argument('--baseline', nargs='+', type=Path, required=True)
    compare.add_argument('--candidate', nargs='+', type=Path, required=True)
    resources_cmp = sub.add_parser('compare-resources', help='compare matched RAM capture windows')
    resources_cmp.add_argument('--baseline', nargs='+', type=Path, required=True, metavar='JSONL')
    resources_cmp.add_argument('--candidate', nargs='+', type=Path, required=True, metavar='JSONL')
    resources_cmp.add_argument('--start', type=float, required=True)
    resources_cmp.add_argument('--end', type=float, required=True)
    resources_cmp.add_argument('--max-gap', type=float, required=True)
    resources_cmp.add_argument('--cpu', action='store_true', help='also compare the engine CPU time')
    pf = sub.add_parser('preflight', help='read-only RAM and disk snapshot before setup')
    pf.add_argument('--profile', type=Path, default=Path.home() / 'racing8-low-spec')
    sub.add_parser('swap-context', help='read-only snapshot of active swap and host zram RAM allocation')
    args = parser.parse_args()
    if args.mode == 'swap-context':
        try:
            print(json.dumps(swap_context(), indent=2))
        except (OSError, ValueError) as exc:
            parser.exit(1, f'{exc}\n')
        return
    if args.mode == 'preflight':
        try:
            print(json.dumps(preflight(args.profile), indent=2))
        except (OSError, ValueError, KeyError, RuntimeError) as exc:
            parser.exit(1, f'{exc}\n')
        return
    if args.mode == 'compare':
        try:
            paths = args.baseline + args.candidate
            if len({p.resolve() for p in paths}) != len(paths):
                raise ValueError('duplicate input paths are not independent repetitions')
            a = [json.loads(p.read_text()) for p in args.baseline]
            b = [json.loads(p.read_text()) for p in args.candidate]
            print(json.dumps(compare_runs(a, b), indent=2))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            parser.exit(1, f'{exc}\n')
        return
    if args.mode == 'compare-resources':
        try:
            result = compare_resources(args.baseline, args.candidate, args.start, args.end,
                                       args.max_gap, cpu=args.cpu)
            print(json.dumps(result, indent=2))
        except (OSError, ValueError) as exc:
            parser.exit(1, f'{exc}\n')
        return
    if args.mode in ('timeline', 'compare-timeline'):
        if bool(args.drm_driver) != bool(args.drm_counter or args.drm_engine) or (
                args.drm_device and not args.drm_driver):
            (paired if args.mode == 'timeline' else timeline_cmp).error(
                'specify --drm-driver with --drm-counter and/or --drm-engine')
        drm = (args.drm_driver, args.drm_device, args.drm_counter) if args.drm_counter else None
        drm_engine = (args.drm_driver, args.drm_device, args.drm_engine) if args.drm_engine else None
        try:
            if args.mode == 'timeline':
                data = timeline(args.present_csv, args.resources_jsonl, args.first, args.last, args.max_gap,
                                drm=drm, drm_engine=drm_engine, max_sampler_p95_ms=args.max_sampler_p95_ms)
            elif args.baseline_window or args.candidate_window:
                if not (args.baseline_window and args.candidate_window) or (
                        args.baseline or args.candidate or args.first is not None or args.last is not None):
                    timeline_cmp.error('use --baseline-window and --candidate-window alone, without a shared range')
                def windows(rows):
                    return [(Path(present), Path(resources), int(first), int(last))
                            for present, resources, first, last in rows]
                data = compare_timeline_windows(windows(args.baseline_window), windows(args.candidate_window),
                                                args.max_gap, drm=drm, drm_engine=drm_engine,
                                                texture_batch_mib=args.expect_texture_batch_mib,
                                                max_sampler_p95_ms=args.max_sampler_p95_ms)
            else:
                if not args.baseline or not args.candidate or args.first is None or args.last is None:
                    timeline_cmp.error('the shared range requires --baseline, --candidate, --first and --last')
                data = compare_timeline(args.baseline, args.candidate, args.first, args.last, args.max_gap,
                                        drm=drm, drm_engine=drm_engine,
                                        texture_batch_mib=args.expect_texture_batch_mib,
                                        max_sampler_p95_ms=args.max_sampler_p95_ms)
            print(json.dumps(data, indent=2))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            parser.exit(1, f'{exc}\n')
        return
    if args.mode == 'present':
        try:
            print(json.dumps(present_stats(args.input, args.first, args.last), indent=2))
        except (OSError, ValueError, KeyError) as exc:
            parser.exit(1, f'{exc}\n')
        return
    if args.mode == 'frames':
        print(json.dumps(frame_stats([float(x) for x in args.input.read_text().splitlines() if x.strip()]), indent=2))
        return
    if args.pid <= 0 or not all(math.isfinite(x) and x > 0 for x in (args.seconds, args.interval)):
        parser.error('positive PID, interval and duration required')
    if args.mode == 'resources':
        try:
            capture_resources(args.pid, args.output, args.seconds, args.interval)
        except (OSError, ValueError, KeyError) as exc:
            parser.exit(1, f'{exc}\n')
        return
    if args.mode == 'gpu':
        start = time.monotonic()
        samples = 0
        with args.output.open('x') as f:
            while Path(f'/proc/{args.pid}').exists() and time.monotonic() - start < args.seconds:
                row = dict(elapsed_s=round(time.monotonic() - start, 3), **gpu_sample(args.pid))
                f.write(json.dumps(row) + '\n')
                f.flush()
                samples += 1
                time.sleep(args.interval)
        if not samples:
            parser.exit(1, 'no GPU samples collected\n')
        return
    start = time.monotonic()
    with args.output.open('x', newline='') as f:
        writer = None
        while Path(f'/proc/{args.pid}').exists() and time.monotonic() - start < args.seconds:
            row = dict(elapsed_s=round(time.monotonic() - start, 3), **sample(args.pid))
            if writer is None:
                writer = csv.DictWriter(f, fieldnames=row)
                writer.writeheader()
            writer.writerow(row)
            f.flush()
            time.sleep(args.interval)
    if writer is None:
        parser.exit(1, 'no samples collected\n')


if __name__ == '__main__':
    main()
