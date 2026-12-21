# SPDX-License-Identifier: GPL-3.0-or-later
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

script = Path(__file__).resolve().parent.parent / 'tools' / 'low-spec-metrics.py'
if not script.exists():  # standalone test directory
    script = Path(__file__).with_name('low-spec-metrics.py')
spec = importlib.util.spec_from_file_location('low_spec_metrics', script)
metrics = importlib.util.module_from_spec(spec)
spec.loader.exec_module(metrics)


class MetricsTests(unittest.TestCase):
    def test_proc_memory_fields_only_parse_requested_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'meminfo'
            path.write_text('MemAvailable:\t321 kB\nSwapTotal: 800 kB\n'
                            'SwapFree: -10 kB\nMemTotal: 777 kB\n'
                            'MemAvailable: unavailable\nMemAvailable: 310 kB\n'
                            'Unused: ' + '9' * 5000 + ' kB\n')
            self.assertEqual(metrics.fields(path, metrics.SAMPLE_MEM_FIELDS),
                             dict(MemAvailable=310, SwapTotal=800))
            self.assertEqual(metrics.fields(path, metrics.PREFLIGHT_MEM_FIELDS),
                             dict(MemAvailable=310, SwapTotal=800, MemTotal=777))

    def test_swap_context_separates_capacity_occupancy_and_zram_allocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'swaps').write_text(
                'Filename Type Size Used Priority\n'
                '/dev/zram0 partition 1048576 262144 100\n'
                '/dev/zram1 partition 524288 0 90\n'
                '/dev/zram2 partition 524288 0 80\n'
                '/dev/zram3 partition 524288 512 70\n'
                '/dev/disk/by-label/SWAP partition 2048 256 -1\n'
                '/home/private name/swap file 16384 8192 -2\n')
            sys_block = root / 'block'
            for name, stats in (('zram0', '268435456 42949672 50331648 0 0 0 0 0 0'),
                                ('zram1', '0 0 0 0 0'), ('zram3', '1000 invalid 0 0')):
                device = sys_block / name
                device.mkdir(parents=True)
                (device / 'mm_stat').write_text(stats)
            summary = metrics.swap_context(root, sys_block)
            first, empty, missing, malformed, partition, file = summary['devices']
            self.assertEqual(first, dict(type='partition', size_kib=1048576, used_kib=262144,
                                         priority=100, zram_device='zram0', zram_allocated_bytes=50331648))
            self.assertEqual(empty['zram_allocated_bytes'], 0)
            for entry in missing, malformed, partition, file:
                self.assertIsNone(entry['zram_allocated_bytes'])
            self.assertIsNone(partition['zram_device'])
            self.assertIsNone(file['zram_device'])
            self.assertEqual(partition['priority'], -1)
            self.assertNotIn('/home/', json.dumps(summary))
            self.assertNotIn('by-label', json.dumps(summary))
            self.assertGreater(summary['monotonic_ns'], 0)

    def test_swap_context_empty_is_known_but_missing_or_malformed_is_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / 'swaps'
            with self.assertRaises(OSError):
                metrics.swap_context(root, root)
            header = 'Filename Type Size Used Priority\n'
            data.write_text(header)
            self.assertEqual(metrics.swap_context(root, root)['devices'], [])
            for invalid in ('', 'wrong header', header + '/dev/zram0 partition 128 129 100',
                            header + '/dev/zram0 partition 128 -1 100',
                            header + '/dev/zram0 partition 128 10 invalid',
                            header + '/dev/zram0 partition 128 10 100\n' * 2):
                with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, '/proc/swaps'):
                    data.write_text(invalid)
                    metrics.swap_context(root, root)

    def test_swap_context_cli_is_read_only_and_handles_unknown(self):
        with patch.object(sys, 'argv', [str(script), 'swap-context']), \
                patch.object(metrics, 'swap_context', return_value={'devices': []}) as snapshot, \
                patch('builtins.print') as write:
            metrics.main()
            snapshot.assert_called_once_with()
            self.assertEqual(json.loads(write.call_args.args[0]), {'devices': []})

    def test_preflight_uses_available_ram_not_swap_and_does_not_create_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp)
            (proc / 'meminfo').write_text('MemTotal: 3670016 kB\nMemAvailable: 1048576 kB\nSwapTotal: 2097152 kB\nSwapFree: 1048576 kB\n')
            (proc / 'cpuinfo').write_text('model name : Synthetic CPU\n')
            profile = proc / 'new' / 'profile'
            with patch.object(metrics.shutil, 'disk_usage', return_value=SimpleNamespace(free=7 * 1024**3)) as disk:
                result = metrics.preflight(profile, proc)
            disk.assert_called_once_with(proc)
            self.assertEqual(result['cpu_model'], 'Synthetic CPU')
            self.assertEqual(result['ram_available_mib'], 1024)
            self.assertEqual(result['ram_shortfall_mib'], 1024)
            self.assertEqual(result['swap_used_mib'], 1024)
            self.assertFalse(result['build_ram_gate_pass'])
            self.assertFalse(result['base_disk_budget_pass'])
            self.assertFalse(profile.exists())

    def test_preflight_exact_thresholds_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp)
            (proc / 'meminfo').write_text('MemTotal: 3670016 kB\nMemAvailable: 2097152 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n')
            (proc / 'cpuinfo').write_text('')
            with patch.object(metrics.shutil, 'disk_usage', return_value=SimpleNamespace(free=8 * 1024**3)):
                result = metrics.preflight(proc, proc)
            self.assertTrue(result['build_ram_gate_pass'])
            self.assertTrue(result['base_disk_budget_pass'])
            self.assertEqual(result['ram_shortfall_mib'], 0)

    def test_frame_percentiles_are_nearest_rank(self):
        result = metrics.frame_stats(list(range(100, 0, -1)))
        self.assertEqual((result['p95_ms'], result['p99_ms'], result['worst_ms']), (95, 99, 100))
        result = metrics.frame_stats([16])
        self.assertEqual((result['p95_ms'], result['p99_ms']), (16, 16))

    def test_constant(self):
        self.assertEqual(metrics.frame_stats([16] * 100)['mean_fps'], 62.5)

    def test_slow_tail(self):
        result = metrics.frame_stats([16] * 99 + [201])
        self.assertAlmostEqual(result['low_1pct_fps'], 1000 / 201)
        self.assertEqual(result['over_200ms'], 1)

    def test_bad_durations(self):
        for values in ([], [0], [-1], [float('nan')], [float('inf')]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                metrics.frame_stats(values)

    def test_tree_and_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'meminfo').write_text('MemAvailable: 1200 kB\nSwapTotal: 900 kB\nSwapFree: 600 kB\n')
            (root / 'vmstat').write_text('pswpin 2\npswpout 9\n')
            for pid, parent in ((1, 0), (2, 1), (3, 2), (4, 0)):
                p = root / str(pid)
                p.mkdir()
                (p / 'stat').write_text(f'{pid} (process (name)) S {parent} 0')
                if pid != 3:
                    (p / 'smaps_rollup').write_text('Pss: 100 kB\nSwapPss: 20 kB\n')
            result = metrics.sample(1, root)
            self.assertEqual(metrics.descendants(1, root), {1, 2, 3})
            self.assertEqual(result['processes'], 2)
            self.assertEqual(result['missing'], 1)
            self.assertEqual(result['pss_kib'], 200)
            self.assertEqual(result['swap_pss_kib'], 40)
            self.assertEqual(result['swap_used_kib'], 300)
            self.assertEqual(result['pswpout_pages'], 9)

    def test_process_stat_only_reads_through_start_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp)
            path = proc / '15'
            path.mkdir()
            stat = path / 'stat'
            fields = ['S', *map(str, range(4, 23))]
            for suffix in ('', ' 0 0 ignored trailing fields', '\t\n'):
                stat.write_text('15 (renderer) (worker)) ' + '\t'.join(fields) + suffix)
                self.assertEqual(metrics.process_stat(15, proc), (22, 14, 15, 10, 12))
            for changed in (['Z', *fields[1:]], ['X', *fields[1:]], fields[:-1],
                            [*fields[:-1], 'invalid']):
                stat.write_text('15 (renderer) ' + ' '.join(changed))
                self.assertIsNone(metrics.process_stat(15, proc))

    def test_descendant_scan_ignores_unused_stat_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for pid, stat in {
                10: '10 (root (worker)) S 0',
                11: '11 (child) with parens)\tR\t10\t' + '0 ' * 49,
                12: '12 (child no suffix) S 11',
                13: '13 no closing delimiter S 10',
                14: '14 (truncated) S',
                15: '15 (invalid parent) S not-an-integer',
                16: '16 (unrelated) S 0',
                17: None,
            }.items():
                entry = root / str(pid)
                entry.mkdir()
                if stat is not None:
                    (entry / 'stat').write_text(stat)
            self.assertEqual(metrics.descendants(10, root), {10, 11, 12})
            self.assertEqual(metrics.descendants(16, root), {16})

    def test_vmstat_swap_reads_only_exact_counters(self):
        vmstat = ('nr_free_pages 123\npswpin_aux 999\n'
                  '  pswpout\t987654321098\nfuture_counter multiple values\npswpin 0')
        self.assertEqual(metrics.swap_page_counts(vmstat), (0, 987654321098))
        with self.assertRaises(KeyError):
            metrics.swap_page_counts('pswpin 0\npswpout_aux 7\n')
        with self.assertRaises(ValueError):
            metrics.swap_page_counts('pswpin 0\npswpout 7 unexpected\n')

    def test_boot_fingerprint_reads_only_ephemeral_kernel_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp)
            self.assertIsNone(metrics.linux_boot_fingerprint(proc))
            boot = proc / 'sys/kernel/random/boot_id'
            boot.parent.mkdir(parents=True)
            raw = '01234567-890a-4bcd-8ef0-123456789abc'
            boot.write_text(raw + '\n')
            known = metrics.linux_boot_fingerprint(proc)
            self.assertRegex(known, r'^[0-9a-f]{64}$')
            self.assertNotIn(raw, known)
            boot.write_text(raw.upper() + '\n')
            self.assertEqual(metrics.linux_boot_fingerprint(proc), known)
            for invalid in (b'not-a-uuid', b'\xff'):
                boot.write_bytes(invalid)
                self.assertIsNone(metrics.linux_boot_fingerprint(proc))

    def test_resource_capture_uses_one_tree_per_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp)
            for pid, parent in ((10, 0), (11, 10), (12, 0)):
                root = proc / str(pid)
                (root / 'fdinfo').mkdir(parents=True)
                tail = ' '.join(['S', str(parent)] + ['0'] * 5 + ['400', '321', '17', '27', '16', '7'] + ['0'] * 6 + ['123'])
                (root / 'stat').write_text(f'{pid} (name with (parentheses)) {tail}')
                (root / 'smaps_rollup').write_text(
                    f'Pss: 100 kB\nSwapPss: 20 kB\nPss_Anon: {pid} kB\n'
                    f'Pss_File: {90-pid} kB\nPss_Shmem: 9 kB\n')
                (root / 'fdinfo' / '5').write_text(
                    'drm-driver: i915\ndrm-client-id: 2\ndrm-memory-system: 512 KiB\n')
            (proc / 'meminfo').write_text('MemAvailable: 4096 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n')
            (proc / 'vmstat').write_text('pswpin 0\npswpout 0\n')
            output = proc / 'capture.jsonl'
            with patch.object(metrics, 'linux_boot_fingerprint', return_value='a' * 64) as boot, \
                 patch.object(metrics, 'descendants', wraps=metrics.descendants) as scan, \
                 patch.object(metrics.time, 'monotonic', side_effect=[0, .1, 1.1]), \
                 patch.object(metrics.time, 'clock_gettime_ns', side_effect=[100_000_000, 105_000_000]), \
                 patch.object(metrics.time, 'process_time_ns', side_effect=[500, 700_500]):
                self.assertEqual(metrics.capture_resources(10, output, 1, 1, proc), 1)
            scan.assert_called_once_with(10, proc)
            boot.assert_called_once_with(proc)
            row = json.loads(output.read_text())
            self.assertEqual((row['elapsed_s'], row['sample_ms']), (.1, 5))
            self.assertEqual(row['sample_end_monotonic_ns'] - row['monotonic_ns'], 5_000_000)
            self.assertEqual(row['sampler_sleep_s'], 1)
            self.assertEqual(row['linux_boot_fingerprint'], 'a' * 64)
            self.assertEqual(row['sample_cpu_ns'], 700_000)
            self.assertEqual(row['memory']['pss_kib'], 200)
            self.assertEqual(row['memory']['pss_components_kib'], dict(anon=21, file=159, shmem=18))
            child = proc / '11' / 'smaps_rollup'
            child.write_text('Pss: 100 kB\nSwapPss: 20 kB\nPss_Anon: 90 kB\nPss_File: 9 kB\n')
            partial = metrics.sample(10, proc)
            self.assertEqual(partial['pss_kib'], 200)
            self.assertIsNone(partial['pss_components_kib'])
            self.assertEqual(row['engine_cpu'], dict(pid=10, start_ticks=123, ticks=23, user_ticks=16, system_ticks=7,
                                                    ticks_per_second=os.sysconf('SC_CLK_TCK')))
            self.assertEqual(row['engine_page_faults'], dict(minor=400, major=17))
            clients = row['gpu']['clients']
            self.assertEqual(len(clients), 1)
            self.assertEqual([owner['pid'] for owner in clients[0]['owners']], [10, 11])
            self.assertEqual(clients[0]['counters']['drm-memory-system'], '512 KiB')

    def test_resource_capture_discards_row_on_pid_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp)
            output = proc / 'capture.jsonl'
            with patch.object(metrics, 'process_stat', side_effect=[(23, 0, 0, 0, 0), (23, 0, 0, 0, 0), (24, 0, 0, 0, 0)]), \
                 patch.object(metrics, 'descendants', return_value={10}), \
                 patch.object(metrics, 'sample', return_value={}), \
                 patch.object(metrics, 'gpu_sample', return_value={}):
                with self.assertRaisesRegex(ValueError, 'no resource samples'):
                    metrics.capture_resources(10, output, 1, 1, proc)
            self.assertEqual(output.read_text(), '')
            missing = proc / 'missing.jsonl'
            with self.assertRaisesRegex(ValueError, 'PID is not readable'):
                metrics.capture_resources(10, missing, 1, 1, proc)
            self.assertFalse(missing.exists())

    def resource_file(self, path, pss, times=range(6), missing_at=None):
        rows = [dict(elapsed_s=t, memory=dict(processes=1, missing=int(t == missing_at),
                     pss_kib=pss + t, swap_pss_kib=0, mem_available_kib=5000-pss-t)) for t in times]
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
        return path

    @staticmethod
    def write_pss_components(path, samples):
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        for row, value in zip(rows, samples):
            row['memory']['pss_components_kib'] = value
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows))

    def test_pss_composition_distinguishes_total_peak_from_component_peaks(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.resource_file(Path(tmp) / 'resources', 1000)
            values = [None, dict(anon=790, file=210, shmem=0),
                      dict(anon=600, file=390, shmem=11), dict(anon=620, file=300, shmem=80),
                      dict(anon=705, file=280, shmem=18), None]
            self.write_pss_components(path, values)
            report = metrics.resource_stats(path, 1, 5, 1.5)
            self.assertEqual(report['peak_pss_kib'], 1004)
            self.assertEqual(report['pss_composition'],
                             dict(at_total_peak_kib=dict(anon=705, file=280, shmem=18),
                                  component_peaks_kib=dict(anon=790, file=390, shmem=80)))
            for bad in (None, {}, dict(anon=True, file=0, shmem=0),
                        dict(anon=2000, file=0, shmem=0), dict(anon=-1, file=0, shmem=0)):
                with self.subTest(bad=bad):
                    partial = list(values)
                    partial[2] = bad
                    self.write_pss_components(path, partial)
                    report = metrics.resource_stats(path, 1, 5, 1.5)
                    self.assertIsNone(report['pss_composition'])
                    self.assertEqual(report['peak_pss_kib'], 1004)

    @staticmethod
    def write_boot_fingerprints(path, values):
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        values = list(values)
        if len(values) != len(rows):
            raise AssertionError('test requires one fingerprint per sample')
        for row, value in zip(rows, values):
            row['linux_boot_fingerprint'] = value
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows))

    def test_resource_comparison_checks_boot_across_runs_and_inside_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = [self.resource_file(root / f'a{i}', 1000+i) for i in range(3)]
            b = [self.resource_file(root / f'b{i}', 900+i) for i in range(3)]
            same, other = 'a' * 64, 'b' * 64
            for path in a + b:
                # Values before and after the selected interval are irrelevant.
                self.write_boot_fingerprints(path, [other, same, same, same, same, other])
            result = self.assert_boot_report(a, b, matched=True, complete=6)
            self.assertNotIn(same, json.dumps(result))
            self.write_boot_fingerprints(a[0], [None, same, None, same, same, None])
            self.assert_boot_report(a, b, matched=False, complete=5)
            self.write_boot_fingerprints(b[0], [other] * 6)
            with self.assertRaisesRegex(ValueError, 'Linux boot differs between runs'):
                metrics.compare_resources(a, b, 1, 5, 1.5)
            for value, message in ((other, 'Linux boot differs within'), ('malformed', 'invalid Linux boot')):
                self.write_boot_fingerprints(a[0], [same, same, value, same, same, same])
                with self.assertRaisesRegex(ValueError, message):
                    metrics.resource_stats(a[0], 1, 5, 1.5)

    def assert_boot_report(self, a, b, *, matched, complete):
        result = metrics.compare_resources(a, b, 1, 5, 1.5)
        self.assertEqual(result['linux_boot'], dict(all_samples_matched=matched,
                                                   runs_with_complete_metadata=complete, total_runs=6))
        return result

    def test_resource_comparison_uses_window_and_handles_zero_swap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = [self.resource_file(root / f'a{i}', 1000+i) for i in range(3)]
            b = [self.resource_file(root / f'b{i}', 900+i, missing_at=0) for i in range(3)]
            result = metrics.compare_resources(a, b, 1, 5, 1.5)
            self.assertFalse(result['linux_boot']['all_samples_matched'])
            self.assertEqual(result['linux_boot']['runs_with_complete_metadata'], 0)
            self.assertEqual(result['candidate_samples'], [4, 4, 4])
            self.assertEqual(result['baseline_pss_composition'], [None]*3)
            self.assertEqual(result['baseline_host_swap_io'], [None]*3)
            self.assertEqual(result['candidate_host_memory_pressure'], [None]*3)
            self.assertEqual(result['baseline_host_cpu_pressure'], [None]*3)
            self.assertEqual(result['candidate_host_io_pressure'], [None]*3)
            for i, path in enumerate(b):
                self.write_psi(path, [f'some total={1000 + j*i}' for j in range(6)], resource='cpu')
                self.write_psi(path, [(1000 + j*20, 300 + j) for j in range(6)], resource='io')
            psi = metrics.compare_resources(a, b, 1, 5, 1.5)
            self.assertEqual(psi['candidate_host_cpu_pressure'],
                             [dict(some_ms=i*.003, sampled_s=3) for i in range(3)])
            self.assertEqual(psi['candidate_host_io_pressure'],
                             [dict(some_ms=.06, full_ms=.003, sampled_s=3)]*3)
            self.assertEqual(psi['metrics'], result['metrics'])
            self.assertEqual(result['metrics']['peak_pss_kib']['baseline'], [1004, 1005, 1006])
            self.assertEqual(result['metrics']['peak_pss_kib']['delta_kib'], -100)
            self.assertEqual(result['metrics']['peak_pss_kib']['screen'], 'improved')
            self.assertEqual(result['metrics']['peak_swap_pss_kib']['screen'], 'overlap')
            self.assertEqual(result['metrics']['min_host_available_kib']['screen'], 'improved')
            reverse = metrics.compare_resources(b, a, 1, 5, 1.5)
            self.assertEqual(reverse['metrics']['peak_pss_kib']['screen'], 'regressed')

    def test_resource_comparison_rejects_gaps_bad_order_and_missing_pss(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'run'
            cases = (
                ((0, 1, 2, 3), None, 'incomplete capture window'),
                ((0, 1, 3, 4, 5), None, 'gap in capture window'),
                ((0, 3, 4, 5), None, 'gap in capture window'),
                ((0, 1, 2, 2, 3, 4, 5), None, 'strictly increasing'),
                (range(6), 3, 'incomplete process memory'),
            )
            for times, missing, error in cases:
                with self.subTest(times=times, missing=missing), self.assertRaisesRegex(ValueError, error):
                    metrics.resource_stats(self.resource_file(p, 1000, times, missing), 1, 5, 1.5)

    def test_engine_cpu_rate_is_tick_delta_over_measured_span(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def cpu_run(name, cores):
                p = self.resource_file(root / name, 1000)
                rows = [json.loads(line) for line in p.read_text().splitlines()]
                for row in rows:
                    row['engine_cpu'] = dict(pid=20, start_ticks=100, ticks_per_second=100,
                                             ticks=1000 + cores * 100 * row['elapsed_s'])
                p.write_text(''.join(json.dumps(row) + '\n' for row in rows))
                return p
            a = [cpu_run(f'a{i}', 2) for i in range(3)]
            b = [cpu_run(f'b{i}', 1) for i in range(3)]
            report = metrics.compare_resources(a, b, 1, 5, 1.5, cpu=True)
            self.assertEqual(report['metrics']['engine_cpu_avg_cores']['delta_cores'], -1)
            self.assertEqual(report['baseline_cpu_sampled_s'], [3, 3, 3])
            self.assertEqual(report['baseline_cpu_modes'], [None] * 3)
            p = cpu_run('bad', 1)
            rows = [json.loads(line) for line in p.read_text().splitlines()]
            for change in ({'start_ticks': 999}, {'ticks': 0}, {'pid': 21}):
                changed = rows[3] | {'engine_cpu': rows[3]['engine_cpu'] | change}
                bad = rows[:3] + [changed] + rows[4:]
                p.write_text(''.join(json.dumps(row) + '\n' for row in bad))
                with self.assertRaisesRegex(ValueError, 'counters reset or process changed'):
                    metrics.resource_stats(p, 1, 5, 1.5, cpu=True)
            p = self.resource_file(root / 'old', 1000)
            with self.assertRaisesRegex(ValueError, 'no engine CPU samples'):
                metrics.resource_stats(p, 1, 5, 1.5, cpu=True)

    def test_cpu_mode_counters_use_complete_window_and_degrade_to_aggregate(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = self.resource_file(Path(tmp) / 'modes.jsonl', 4096)
            rows = [json.loads(line) for line in p.read_text().splitlines()]
            for i, row in enumerate(rows):
                row['engine_cpu'] = dict(pid=10, start_ticks=90, ticks_per_second=100,
                                         user_ticks=100 + i * 125, system_ticks=200 + i * 25,
                                         ticks=300 + i * 150)
            rows[0]['engine_cpu'].pop('user_ticks')  # outside the window
            for change in (None, {'user_ticks': None}, {'user_ticks': True}, {'system_ticks': 100},
                           {'user_ticks': 50, 'system_ticks': 700}):  # user counter drops but sum holds
                changed = dict(rows[3]['engine_cpu'])
                if change:
                    changed.update(change)
                p.write_text(''.join(json.dumps(row) + '\n' for row in
                                     rows[:3] + [rows[3] | {'engine_cpu': changed}] + rows[4:]))
                with self.subTest(change=change):
                    report = metrics.resource_stats(p, 1, 5, 1.5, cpu=True)
                    self.assertEqual(report['engine_cpu_avg_cores'], 1.5)
                    self.assertEqual(report['engine_cpu_modes'], None if change else
                                     dict(user_avg_cores=1.25, system_avg_cores=.25))

    def test_engine_page_faults_in_matched_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            present, resources = self.matched_capture(root, 0, fast=False)
            self.write_sampler_cost(resources, [4]*8 + [250, 4, 4])
            rows = [json.loads(line) for line in resources.read_text().splitlines()]
            for i, row in enumerate(rows):
                row['engine_page_faults'] = dict(minor=100 + 100*i, major=5)
            # The last read begins before the finish but completes after it;
            # its higher counts must not leak into the comparison.
            rows[8]['engine_page_faults'] = dict(minor=7000, major=620)
            del rows[0]['engine_page_faults']  # before the start marker, ignored
            def commit():
                resources.write_text(''.join(json.dumps(row) + '\n' for row in rows))
            def summary():
                return metrics.timeline(present, resources, 10, 210, .75)['resources']
            commit()
            self.assertEqual(summary()['engine_page_faults'], dict(minor=600, major=0, sampled_s=3))
            for bad in ({'minor': 100, 'major': 5}, {'minor': 400, 'major': True},
                        {'minor': 400}, None):
                rows[3]['engine_page_faults'] = bad
                commit()
                with self.subTest(bad=bad):
                    result = summary()
                    self.assertIsNone(result['engine_page_faults'])
                    self.assertEqual(result['engine_cpu_avg_cores'], 2)
            rows[3]['engine_page_faults'] = dict(minor=400, major=5)
            commit()
            a = [resources] + [self.matched_capture(root, i, fast=False)[1] for i in (1, 2)]
            b = [self.matched_capture(root, i, fast=True)[1] for i in (3, 4, 5)]
            comparison = metrics.compare_resources(a, b, .5, 4, .75, cpu=True)
            self.assertEqual(comparison['baseline_engine_page_faults'][0],
                             dict(minor=600, major=0, sampled_s=3))
            self.assertEqual(comparison['candidate_engine_page_faults'], [None]*3)

    def test_resource_comparison_rejects_nonindependent_captures(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runs = [self.resource_file(root / str(i), 1000+i) for i in range(5)]
            alias = root / 'alias'
            os.link(runs[0], alias)
            with self.assertRaisesRegex(ValueError, 'duplicate capture'):
                metrics.compare_resources(runs[:3], runs[3:] + [alias], 1, 5, 1.5)
            with self.assertRaisesRegex(ValueError, 'three independent'):
                metrics.compare_resources(runs[:2], runs[2:], 1, 5, 1.5)

    def test_elapsed_resource_comparison_checks_engine_sessions_without_cpu(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = [self.resource_file(root / str(i), 1000+i) for i in range(6)]
            for i, path in enumerate(paths):
                rows = [json.loads(line) for line in path.read_text().splitlines()]
                for row in rows:
                    row.update(linux_boot_fingerprint='a'*64,
                               engine_cpu=dict(pid=20, start_ticks=100+i))
                path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
            args = (paths[:3], paths[3:], 1, 5, 1.5)
            self.assertEqual(metrics.compare_resources(*args)['engine_sessions_checked'], 6)
            rows = [json.loads(line) for line in paths[-1].read_text().splitlines()]
            for row in rows:
                row['engine_cpu']['start_ticks'] = 100
            paths[-1].write_text(''.join(json.dumps(row) + '\n' for row in rows))
            with self.assertRaisesRegex(ValueError, 'duplicate engine sessions'):
                metrics.compare_resources(*args)

            # Same PID, different process start before the measured interval.
            rows[0]['engine_cpu']['start_ticks'] = 105
            paths[-1].write_text(''.join(json.dumps(row) + '\n' for row in rows))
            with self.assertRaisesRegex(ValueError, 'engine session changed'):
                metrics.compare_resources(*args)

    def matched_capture(self, root, i, *, fast, device='0000:00:02.0', overflows=0):
        present = root / f'run-{i}.csv'
        resources = root / f'run-{i}.jsonl'
        pid = 80+i
        start = 20_000_000_000+i*10_000_000_000
        frame_ms = 16 if fast else 20
        present.write_text('frame,interval_ms,ring_used_bytes,ring_capacity_bytes,ring_overflows,monotonic_ns,pid\n'
                           + ''.join(f'{10+j},{frame_ms},64,1024,{overflows},{start+j*frame_ms*1000000},{pid}\n'
                                     for j in range(201)))
        pss = 2000 if fast else 3000
        rows = [dict(elapsed_s=j/2, monotonic_ns=start-200_000_000+j*500_000_000,
                     memory=dict(processes=1, missing=0, pss_kib=pss, swap_pss_kib=0,
                                 mem_available_kib=8000-pss),
                     engine_cpu=dict(pid=pid, start_ticks=100, ticks=j*(50 if fast else 100),
                                     ticks_per_second=100),
                     gpu=dict(clients=[dict(driver='i915', device=device, client_id=str(i),
                                            owners=[dict(pid=pid)],
                                            counters={'drm-resident-memory': ('64 MiB' if fast else '96 MiB')})]))
                for j in range(11)]
        resources.write_text(''.join(json.dumps(row)+'\n' for row in rows))
        return present, resources

    def write_sampler_cost(self, path, costs):
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        for row, cost in zip(rows, costs):
            if cost is not None:
                row['sample_ms'] = cost
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows))

    @staticmethod
    def write_sampler_sleep(path, values):
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        for row, value in zip(rows, values):
            if value is not None:
                row['sampler_sleep_s'] = value
            else:
                row.pop('sampler_sleep_s', None)
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows))

    def test_timeline_reports_capture_setting_and_observed_cadence_in_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            present, resources = self.matched_capture(Path(tmp), 0, fast=False)
            usage = metrics.timeline(present, resources, 10, 210, .75)['resources']
            self.assertIsNone(usage['sampling_cadence']['requested_sleep_s'])
            self.write_sampler_sleep(resources, [.25]*11)
            cadence = metrics.timeline(present, resources, 10, 210, .75)['resources']['sampling_cadence']
            self.assertEqual(cadence['requested_sleep_s'], .25)
            self.assertAlmostEqual(cadence['observed_median_gap_s'], .5)
            self.assertAlmostEqual(cadence['observed_max_gap_s'], .5)
            for values, error in (([.25, .25, .5] + [.25]*8, 'changes within'),
                                  ([.25, .25, None] + [.25]*8, 'incomplete'),
                                  ([.25, .25, False] + [.25]*8, 'invalid sampler sleep')):
                self.write_sampler_sleep(resources, values)
                with self.assertRaisesRegex(ValueError, error):
                    metrics.timeline(present, resources, 10, 210, .75)

    def test_window_does_not_hide_invalid_capture_sleep_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            present, resources = self.matched_capture(Path(tmp), 0, fast=False)
            for index in (0, 10):  # Before and after the selected markers.
                for value, error in ((.5, 'changes within'), (None, 'incomplete'),
                                     (False, 'invalid sampler sleep'),
                                     (float('inf'), 'invalid sampler sleep'),
                                     (10**400, 'invalid sampler sleep')):
                    with self.subTest(index=index, value=value):
                        values = [.25]*11
                        values[index] = value
                        self.write_sampler_sleep(resources, values)
                        with self.assertRaisesRegex(ValueError, error):
                            metrics.timeline(present, resources, 10, 210, .75)

    def test_joint_comparison_reports_boot_coverage_and_rejects_a_reboot(self):
        with tempfile.TemporaryDirectory() as tmp:
            pairs = [self.matched_capture(Path(tmp), i, fast=i >= 3) for i in range(6)]
            for _, path in pairs:
                self.write_boot_fingerprints(path, ['a' * 64] * 11)
            result = metrics.compare_timeline(pairs[:3], pairs[3:], 10, 210, .75)
            self.assertEqual(result['linux_boot'], dict(all_samples_matched=True,
                                                       runs_with_complete_metadata=6, total_runs=6))
            self.write_boot_fingerprints(pairs[-1][1], ['b' * 64] * 11)
            with self.assertRaisesRegex(ValueError, 'Linux boot differs between runs'):
                metrics.compare_timeline(pairs[:3], pairs[3:], 10, 210, .75)

    def test_ab_rejects_mismatched_sampling_even_with_valid_timestamp_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pairs = [self.matched_capture(root, i, fast=i >= 3) for i in range(6)]
            left, right = pairs[:3], pairs[3:]
            logs = [pair[1] for pair in pairs]
            for path in logs[:-1]:
                self.write_sampler_sleep(path, [.25]*11)
            legacy = metrics.compare_timeline(left, right, 10, 210, .75)
            self.assertIsNone(legacy['runs']['candidate'][-1]['sampling_cadence']['requested_sleep_s'])
            self.write_sampler_sleep(logs[-1], [.5]*11)
            with self.assertRaisesRegex(ValueError, 'differs between runs'):
                metrics.compare_timeline(left, right, 10, 210, .75)
            with self.assertRaisesRegex(ValueError, 'differs between runs'):
                metrics.compare_resources(logs[:3], logs[3:], 0, 3, .75)
            self.write_sampler_sleep(logs[-1], [.25]*11)
            result = metrics.compare_resources(logs[:3], logs[3:], 0, 3, .75)
            self.assertEqual(result['candidate_cadence'][-1]['requested_sleep_s'], .25)

    def test_sampler_durations_are_local_to_the_replay_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            present, resources = self.matched_capture(root, 0, fast=False)
            self.assertIsNone(metrics.timeline(present, resources, 10, 210, .75)['resources']['sampler'])
            self.write_sampler_cost(resources, [999, 2, 3, 4, 4, 4, 4, 6, 8, 999, 999])
            sampler = metrics.timeline(present, resources, 10, 210, .75,
                                       max_sampler_p95_ms=8)['resources']['sampler']
            self.assertEqual(sampler, dict(median_ms=4, p95_ms=8, max_ms=8))
            with self.assertRaisesRegex(ValueError, 'sampler p95 8 ms exceeds 7'):
                metrics.timeline(present, resources, 10, 210, .75, max_sampler_p95_ms=7)

    def test_sampler_cpu_is_separate_and_includes_reads_started_inside_markers(self):
        with tempfile.TemporaryDirectory() as tmp:
            present, resources = self.matched_capture(Path(tmp), 0, fast=False)
            self.write_sampler_cost(resources, [4]*8 + [250, 4, 4])
            rows = [json.loads(line) for line in resources.read_text().splitlines()]
            for row, value in zip(rows, [999, 0, 1, 1, 1, 1, 1, 1, 23, 999, 999]):
                row['sample_cpu_ns'] = value * 1_000_000

            def summarize():
                resources.write_text(''.join(json.dumps(row) + '\n' for row in rows))
                return metrics.timeline(present, resources, 10, 210, .75)['resources']

            report = summarize()
            self.assertEqual(report['samples'], 7)
            self.assertEqual(report['sampler']['p95_ms'], 250)
            self.assertEqual(report['sampler_cpu'],
                             dict(samples=8, median_ms=1, p95_ms=23, max_ms=23, total_ms=29))
            for bad in (True, None, -1, 0.5, 1 << 63):
                with self.subTest(bad=bad):
                    rows[2]['sample_cpu_ns'] = bad
                    with self.assertRaisesRegex(ValueError, 'invalid sampler CPU duration'):
                        summarize()
            del rows[2]['sample_cpu_ns']
            partial = summarize()
            self.assertIsNone(partial['sampler_cpu'])
            self.assertEqual(partial['sampler']['p95_ms'], 250)
            for row in rows:
                row['sample_cpu_ns'] = 0
            self.assertEqual(summarize()['sampler_cpu'],
                             dict(samples=8, median_ms=0, p95_ms=0, max_ms=0, total_ms=0))

    def test_ab_preserves_each_runs_sampler_cpu_in_both_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pairs = [self.matched_capture(root, i, fast=(i >= 3)) for i in range(6)]
            logs = [pair[1] for pair in pairs]
            for i, path in enumerate(logs[:-1]):
                rows = [dict(json.loads(line), sample_cpu_ns=i * 1_000_000)
                        for line in path.read_text().splitlines()]
                path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
            timeline = metrics.compare_timeline(pairs[:3], pairs[3:], 10, 210, .75)
            self.assertEqual([r['sampler_cpu']['p95_ms'] for r in timeline['runs']['baseline']], [0, 1, 2])
            self.assertIsNone(timeline['runs']['candidate'][-1]['sampler_cpu'])
            memory = metrics.compare_resources(logs[:3], logs[3:], 0, 3, .75)
            self.assertEqual(memory['candidate_sampler_cpu'][1]['p95_ms'], 4)
            self.assertIsNone(memory['candidate_sampler_cpu'][-1])

    def test_resource_read_crossing_finish_marker_cannot_set_peak(self):
        with tempfile.TemporaryDirectory() as tmp:
            present, resources = self.matched_capture(Path(tmp), 0, fast=False)
            # Read 8 begins at 3.8 s but ends past the 4.0 s marker.
            self.write_sampler_cost(resources, [4]*8 + [250, 4, 4])
            rows = [json.loads(line) for line in resources.read_text().splitlines()]
            rows[8]['memory']['pss_kib'] = 9000
            rows[8]['memory']['swap_pss_kib'] = 500
            rows[8]['engine_cpu']['ticks'] += 700
            rows[8]['gpu']['clients'][0]['counters']['drm-resident-memory'] = '144 MiB'
            resources.write_text(''.join(json.dumps(row) + '\n' for row in rows))
            drm = ('i915', None, 'drm-resident-memory')
            report = metrics.timeline(present, resources, 10, 210, .75, drm=drm)['resources']
            self.assertEqual(report['samples'], 7)
            self.assertEqual(report['boundary_samples_skipped'], 1)
            self.assertEqual(report['peak_pss_kib'], 3000)
            self.assertEqual(report['peak_swap_pss_kib'], 0)
            self.assertEqual(report['engine_cpu_avg_cores'], 2)
            self.assertEqual(report['drm_memory']['peak_bytes'], 96*1024**2)
            self.assertEqual(report['sampler']['p95_ms'], 250)
            with self.assertRaisesRegex(ValueError, 'sampler p95 250 ms exceeds'):
                metrics.timeline(present, resources, 10, 210, .75, max_sampler_p95_ms=80)
            with self.assertRaisesRegex(ValueError, 'incomplete capture window'):
                metrics.timeline(present, resources, 10, 210, .65)
            self.write_sampler_cost(resources, [4]*8 + [200, 4, 4])
            at_finish = metrics.timeline(present, resources, 10, 210, .75)['resources']
            self.assertEqual(at_finish['boundary_samples_skipped'], 0)
            self.assertEqual(at_finish['peak_pss_kib'], 9000)

    def test_exact_resource_read_end_matches_marker_without_rounding(self):
        with tempfile.TemporaryDirectory() as tmp:
            present, resources = self.matched_capture(Path(tmp), 0, fast=False)
            self.write_sampler_cost(resources, [4]*8 + [200, 4, 4])
            rows = [json.loads(line) for line in resources.read_text().splitlines()]
            for row in rows:
                row['sample_end_monotonic_ns'] = row['monotonic_ns'] + round(row['sample_ms'] * 1e6)
            rows[8]['memory']['pss_kib'] = 9000
            def analyze():
                resources.write_text(''.join(json.dumps(row) + '\n' for row in rows))
                return metrics.timeline(present, resources, 10, 210, .75)['resources']
            exact = rows[8]['sample_end_monotonic_ns']
            self.assertEqual(analyze()['peak_pss_kib'], 9000)
            rows[8]['sample_end_monotonic_ns'] = exact + 1
            result = analyze()
            self.assertEqual(result['boundary_samples_skipped'], 1)
            self.assertEqual(result['peak_pss_kib'], 3000)
            for value, reason in (
                (True, 'invalid exact resource read timing'),
                (rows[8]['monotonic_ns'] - 1, 'invalid exact resource read timing'),
                (rows[9]['monotonic_ns'] + 1, 'overlapping resource read intervals'),
            ):
                rows[8]['sample_end_monotonic_ns'] = value
                with self.subTest(value=value), self.assertRaisesRegex(ValueError, reason):
                    analyze()
            del rows[8]['sample_end_monotonic_ns']
            with self.assertRaisesRegex(ValueError, 'exact resource read timing changes'):
                analyze()

    def test_exact_boundary_overhead_is_separate_from_peaks_and_sampler_cost(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pairs = [self.matched_capture(root, i, fast=False) for i in range(6)]
            present, resources = pairs[0]
            legacy = metrics.timeline(present, resources, 10, 210, .75)['resources']
            self.assertIsNone(legacy['boundary_read_overhead'])
            rows = [json.loads(line) for line in resources.read_text().splitlines()]
            for row in rows:
                row['sample_end_monotonic_ns'] = row['monotonic_ns'] + 4_000_000
            # Carry-in is not in the sampler gate; the finish-straddling
            # read is charged in full there, and neither can set a RAM peak.
            for index, cost in ((0, 250_000_000), (8, 201_000_000)):
                rows[index]['sample_end_monotonic_ns'] = rows[index]['monotonic_ns'] + cost
                rows[index]['memory']['pss_kib'] = 90_000
            def save():
                resources.write_text(''.join(json.dumps(row) + '\n' for row in rows))
            save()
            exact = metrics.timeline(present, resources, 10, 210, .75)['resources']
            expected = dict(samples=2, overlap_ms=250, max_overlap_ms=200)
            self.assertEqual(exact['boundary_read_overhead'], expected)
            self.assertEqual(exact['sampler']['p95_ms'], 201)
            self.assertEqual(exact['peak_pss_kib'], 3_000)
            ab = metrics.compare_timeline(pairs[:3], pairs[3:], 10, 210, .75)
            self.assertEqual(ab['runs']['baseline'][0]['boundary_read_overhead'], expected)
            self.assertIsNone(ab['runs']['candidate'][0]['boundary_read_overhead'])
            rows[0]['sample_end_monotonic_ns'] = rows[0]['monotonic_ns'] + 200_000_000
            rows[8]['sample_end_monotonic_ns'] = rows[8]['monotonic_ns'] + 200_000_000
            save()
            at_markers = metrics.timeline(present, resources, 10, 210, .75)['resources']
            self.assertEqual(at_markers['boundary_read_overhead'],
                             dict(samples=0, overlap_ms=0, max_overlap_ms=0))

    def test_exact_sleep_excess_excludes_previous_read_cost_and_boundary_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pairs = [self.matched_capture(root, i, fast=False) for i in range(6)]
            present, resources = pairs[0]
            rows = [json.loads(line) for line in resources.read_text().splitlines()]
            for i, row in enumerate(rows):
                row['sampler_sleep_s'] = .25
                cost = {0: 250, 3: 220, 8: 201}.get(i, 100)
                row['sample_end_monotonic_ns'] = row['monotonic_ns'] + cost * 1_000_000
            def save():
                resources.write_text(''.join(json.dumps(row) + '\n' for row in rows))
            save()
            report = metrics.timeline(present, resources, 10, 210, .75)['resources']
            excess = report['sampling_sleep_excess']
            self.assertEqual(excess['intervals'], 6)
            for key in ('median_ms', 'p95_ms', 'max_ms'):
                self.assertAlmostEqual(excess[key], 150)
            # Compare matched sleep configurations; legacy samples cannot
            # report excess without exact read endpoints.
            for _, path in pairs[1:]:
                legacy = [json.loads(line) for line in path.read_text().splitlines()]
                for row in legacy:
                    row['sampler_sleep_s'] = .25
                path.write_text(''.join(json.dumps(row) + '\n' for row in legacy))
            ab = metrics.compare_timeline(pairs[:3], pairs[3:], 10, 210, .75)
            self.assertEqual(ab['runs']['baseline'][0]['sampling_sleep_excess'], excess)
            self.assertIsNone(ab['runs']['candidate'][0]['sampling_sleep_excess'])
            for row in rows:
                del row['sampler_sleep_s']
            save()
            no_sleep = metrics.timeline(present, resources, 10, 210, .75)['resources']
            self.assertIsNone(no_sleep['sampling_sleep_excess'])

    @staticmethod
    def write_host_swap(path, values):
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        for row, value in zip(rows, values):
            if value is not None:
                row['memory']['pswpin_pages'], row['memory']['pswpout_pages'] = value
            else:
                row['memory'].pop('pswpin_pages', None)
                row['memory'].pop('pswpout_pages', None)
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows))

    def test_host_swap_io_excludes_pre_window_and_crossing_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            present, resources = self.matched_capture(Path(tmp), 0, fast=False)
            self.write_sampler_cost(resources, [4]*8 + [250, 4, 4])
            self.write_host_swap(resources, [(1, 2)] + [(100+j*4, 200+j*9) for j in range(7)]
                                 + [(1000, 2000)]*3)
            result = metrics.timeline(present, resources, 10, 210, .75)['resources']
            self.assertEqual(result['host_swap_io'], dict(in_pages=24, out_pages=54, sampled_s=3))
            self.assertEqual(result['peak_swap_pss_kib'], 0)

    def test_host_swap_distinguishes_missing_zero_and_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.resource_file(Path(tmp) / 'resources', 1000)
            self.assertIsNone(metrics.resource_stats(path, 1, 5, 1.5)['host_swap_io'])
            self.write_host_swap(path, [(10, 20)]*6)
            self.assertEqual(metrics.resource_stats(path, 1, 5, 1.5)['host_swap_io'],
                             dict(in_pages=0, out_pages=0, sampled_s=3))
            self.write_host_swap(path, [(10, 20)]*2 + [None] + [(10, 20)]*3)
            self.assertIsNone(metrics.resource_stats(path, 1, 5, 1.5)['host_swap_io'])
            self.write_host_swap(path, [(10, 20)]*3 + [(10, 19)]*3)
            with self.assertRaisesRegex(ValueError, 'host swap I/O counters reset'):
                metrics.resource_stats(path, 1, 5, 1.5)
            self.write_host_swap(path, [(10, 20)]*3 + [(True, 20)]*3)
            with self.assertRaisesRegex(ValueError, 'invalid host swap I/O counters'):
                metrics.resource_stats(path, 1, 5, 1.5)

    @staticmethod
    def write_swap_config(path, values):
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        for row, value in zip(rows, values):
            row['host_swap'] = value
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows))

    def test_zram_peak_is_host_context_and_excludes_outside_samples(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.resource_file(Path(tmp) / 'resources', 1000)

            def zram(allocated, name='zram0'):
                return dict(type='partition', size_kib=64, priority=100,
                            zram_device=name, zram_allocated_bytes=allocated)

            # Different row ordering is fine. A sample with only one of two
            # allocations readable cannot set the aggregate zram peak.
            self.write_swap_config(path, [
                [], [zram(30), zram(8, 'zram1')], [zram(300), zram(None, 'zram1')],
                [zram(32, 'zram1'), zram(10)], [zram(0), zram(0, 'zram1')], []])
            sample = metrics.resource_stats(path, 1, 5, 1.5)
            self.assertEqual(sample['host_swap']['peak_zram_allocated_bytes'], 42)
            self.assertEqual(sample['host_swap']['zram_allocation_samples'], 3)
            self.assertEqual(sample['peak_swap_pss_kib'], 0)

    def test_resource_comparison_rejects_unequal_observed_cadence_even_without_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = [self.resource_file(root / f'a{i}', 1000, times=[j * 4 for j in range(11)])
                 for i in range(3)]
            b = [self.resource_file(root / f'b{i}', 800, times=[j * 5 for j in range(9)])
                 for i in range(3)]
            # A 25% difference is accepted; a 50% difference is rejected.
            result = metrics.compare_resources(a, b, 0, 40, 7)
            self.assertEqual(result['metrics']['median_pss_kib']['screen'], 'improved')
            slow = self.resource_file(root / 'slow', 800, times=[j * 6 for j in range(7)])
            with self.assertRaisesRegex(ValueError, 'observed resource cadence differs'):
                metrics.compare_resources(a, b[:2] + [slow], 0, 40, 7)

    def test_host_swap_change_rejects_window_or_comparison(self):
        with tempfile.TemporaryDirectory() as tmp:
            one = self.resource_file(Path(tmp) / 'one', 1000)
            two = self.resource_file(Path(tmp) / 'two', 1000)
            item = dict(type='file', size_kib=100, priority=-2)
            self.write_swap_config(one, [None, [], None, [], [], None])
            self.write_swap_config(two, [[item]] * 6)
            left, right = (metrics.resource_stats(p, 1, 5, 1.5) for p in (one, two))
            self.assertEqual(left['host_swap']['configuration'], ())
            self.assertEqual(left['host_swap']['configuration_samples'], 3)
            self.assertIsNone(left['host_swap']['peak_zram_allocated_bytes'])
            with self.assertRaisesRegex(ValueError, 'host swap configuration differs between runs'):
                metrics.comparable_sampling([left], [right])
            self.write_swap_config(one, [None, [], [item], [], [], None])
            with self.assertRaisesRegex(ValueError, 'host swap configuration changes'):
                metrics.resource_stats(one, 1, 5, 1.5)

    @staticmethod
    def write_psi(path, values, *, resource='memory'):
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        for row, value in zip(rows, values):
            raw = value if not isinstance(value, tuple) else (
                f'some avg10=99.00 avg60=0.00 avg300=0.00 total={value[0]}\n'
                f'full avg10=99.00 avg60=0.00 avg300=0.00 total={value[1]}')
            row.setdefault('gpu', {}).setdefault('system_pressure', {})[resource] = raw
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows))

    def test_memory_pressure_uses_only_contained_samples_and_not_rolling_averages(self):
        with tempfile.TemporaryDirectory() as tmp:
            present, resources = self.matched_capture(Path(tmp), 0, fast=False)
            self.write_sampler_cost(resources, [4]*8 + [250, 4, 4])
            self.write_psi(resources, [(1, 0)] + [(10000+j*3500, 1000+j*1000) for j in range(7)]
                                  + [(1000000, 500000)]*3)
            result = metrics.timeline(present, resources, 10, 210, .75)['resources']
            self.assertEqual(result['host_memory_pressure'],
                             dict(some_ms=21, full_ms=6, sampled_s=3))
            self.assertEqual(result['boundary_samples_skipped'], 1)

    def test_memory_pressure_distinguishes_observed_zero_and_unavailable_or_reset(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.resource_file(Path(tmp) / 'resources', 1000)
            summary = lambda: metrics.resource_stats(path, 1, 5, 1.5)
            self.assertIsNone(summary()['host_memory_pressure'])
            self.write_psi(path, [(10000, 100)]*6)
            self.assertEqual(summary()['host_memory_pressure'], dict(some_ms=0, full_ms=0, sampled_s=3))
            for bad in (None, 'some total=10000', 'some total=1 total=2\nfull total=0',
                        'some total=-1\nfull total=0', 'some total=²\nfull total=0',
                        'some total=10000\nfull total=100\nfull total=100', (9999, 100)):
                with self.subTest(bad=bad):
                    self.write_psi(path, [(10000, 100)]*2 + [bad] + [(20000, 200)]*3)
                    self.assertIsNone(summary()['host_memory_pressure'])
                    self.assertEqual(summary()['peak_pss_kib'], 1004)

    def test_cpu_and_io_pressure_are_independent_and_cpu_has_no_full(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.resource_file(Path(tmp) / 'resources', 1000)
            summary = lambda: metrics.resource_stats(path, 1, 5, 1.5)
            self.write_psi(path, [f'some total={1000 + j*500}\nfull total=garbage' for j in range(6)],
                           resource='cpu')
            self.write_psi(path, [(10000, 100)]*6, resource='io')
            self.assertEqual(summary()['host_cpu_pressure'], dict(some_ms=1.5, sampled_s=3))
            self.assertEqual(summary()['host_io_pressure'], dict(some_ms=0, full_ms=0, sampled_s=3))
            self.assertIsNone(summary()['host_memory_pressure'])
            for bad in (None, 'some total=1000', 'full total=1', (9999, 100)):
                with self.subTest(bad=bad):
                    self.write_psi(path, [(10000, 100)]*2 + [bad] + [(20000, 100)]*3, resource='io')
                    self.assertIsNone(summary()['host_io_pressure'])
                    self.assertEqual(summary()['host_cpu_pressure'], dict(some_ms=1.5, sampled_s=3))
            for bad in (None, 'full total=0', 'some total=1 total=2', 'some total=999'):
                with self.subTest(bad=bad):
                    self.write_psi(path, [(10000, 100)]*6, resource='io')
                    self.write_psi(path, ['some total=1000']*2 + [bad] + ['some total=2000']*3,
                                   resource='cpu')
                    self.assertIsNone(summary()['host_cpu_pressure'])
                    self.assertEqual(summary()['host_io_pressure'], dict(some_ms=0, full_ms=0, sampled_s=3))

    def test_sampler_gate_rejects_incomplete_costs_and_applies_to_each_repetition(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pairs = [self.matched_capture(root, i, fast=i >= 3) for i in range(6)]
            cmd = [sys.executable, str(script), 'compare-timeline', '--first', '10', '--last', '210',
                   '--max-gap', '.75', '--max-sampler-p95-ms', '6']
            for i, (present, resources) in enumerate(pairs):
                if i != 5:
                    self.write_sampler_cost(resources, [4] * 11)
                cmd += ['--candidate' if i >= 3 else '--baseline', str(present), str(resources)]
            bad = subprocess.run(cmd, capture_output=True, text=True)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn('sampler durations are incomplete', bad.stderr)
            self.write_sampler_cost(pairs[5][1], [10] * 11)
            bad = subprocess.run(cmd, capture_output=True, text=True)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn('sampler p95 10 ms exceeds 6', bad.stderr)
            self.write_sampler_cost(pairs[5][1], [5] * 11)
            report = json.loads(subprocess.check_output(cmd, text=True))
            self.assertEqual(report['runs']['candidate'][2]['sampler']['p95_ms'], 5)
            self.assertEqual(report['max_sampler_p95_ms'], 6)

    def test_bad_sampler_duration_is_not_treated_as_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for invalid in (True, -1, float('nan'), '4'):
                present, resources = self.matched_capture(root, 0, fast=False)
                self.write_sampler_cost(resources, [invalid] * 11)
                with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'invalid sampler duration'):
                    metrics.timeline(present, resources, 10, 210, .75)

    def test_compare_timeline_cli_keeps_frame_and_resource_deltas_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = [self.matched_capture(root, i, fast=i >= 3) for i in range(6)]
            cmd = [sys.executable, str(script), 'compare-timeline', '--first', '10', '--last', '210',
                   '--max-gap', '.75', '--drm-driver', 'i915', '--drm-counter', 'drm-resident-memory']
            for i, (present, resources) in enumerate(paths):
                self.write_host_swap(resources, [(j * i, 200 + j * 2) for j in range(11)])
                self.write_psi(resources, [(j * i * 1000, j * 500) for j in range(11)])
                self.write_pss_components(resources, [dict(anon=300 + 5*j, file=100 + i, shmem=0)
                                                      for j in range(11)])
                self.write_psi(resources, [f'some total={j * i * 100}' for j in range(11)], resource='cpu')
                self.write_psi(resources, [(j * i * 10, j * 5) for j in range(11)], resource='io')
                rows = [json.loads(line) for line in resources.read_text().splitlines()]
                for j, row in enumerate(rows):
                    cpu = row['engine_cpu']
                    cpu.update(system_ticks=10 * j, user_ticks=cpu['ticks'] - 10 * j)
                    row['engine_page_faults'] = dict(minor=12 * j, major=j)
                resources.write_text(''.join(json.dumps(row) + '\n' for row in rows))
                cmd += ['--candidate' if i >= 3 else '--baseline', str(present), str(resources)]
            report = json.loads(subprocess.check_output(cmd, text=True))
            self.assertEqual(report['frame_range'], [10, 210])
            self.assertEqual(report['pacing']['metrics']['p99_ms']['candidate_median'], 16)
            self.assertEqual(report['pacing']['frame_budget_streaks']['candidate'][0]['60fps'],
                             dict(over_budget=0, longest_streak=0, over_budget_excess_ms=0,
                                  longest_slow_span_ms=0, over_budget_pct=0))
            baseline_budget = report['pacing']['frame_budget_streaks']['baseline'][0]['60fps']
            self.assertEqual(baseline_budget['longest_slow_span_ms'], 4000)
            self.assertAlmostEqual(baseline_budget['over_budget_excess_ms'], 200 * (20 - 1000 / 60))
            self.assertEqual(report['pacing']['metrics']['mean_fps']['delta_percent'], 25)
            self.assertFalse(report['pacing']['m3_certified'])
            self.assertEqual(report['resources']['peak_pss_kib']['delta_kib'], -1000)
            self.assertEqual(report['resources']['peak_swap_pss_kib']['screen'], 'overlap')
            self.assertEqual(report['resources']['engine_cpu_avg_cores']['delta_cores'], -1)
            self.assertEqual(report['resources']['drm_peak_bytes']['delta_bytes'], -(32 << 20))
            self.assertEqual(report['runs']['baseline'][0]['resource_samples'], 8)
            self.assertEqual(report['runs']['candidate'][0]['resource_samples'], 6)
            left = report['runs']['baseline'][0]['engine_cpu_per_present']
            right = report['runs']['candidate'][0]['engine_cpu_per_present']
            self.assertAlmostEqual(left['cpu_ms_per_completion'], 40)
            self.assertEqual(right['completed_intervals'], 157)  # (300, 2800] ms at 16 ms cadence
            self.assertAlmostEqual(right['cpu_ms_per_completion'], 2500 / 157)
            self.assertNotIn('engine_cpu_per_present', report['resources'])
            for label, expected_user in (('baseline', 1.8), ('candidate', .8)):
                modes = report['runs'][label][0]['engine_cpu_modes']
                self.assertAlmostEqual(modes['user_avg_cores'], expected_user)
                self.assertAlmostEqual(modes['system_avg_cores'], .2)
            composition = report['runs']['candidate'][0]['pss_composition']
            self.assertGreater(composition['at_total_peak_kib']['anon'], 300)
            self.assertEqual(composition['at_total_peak_kib']['file'], 103)
            self.assertNotIn('pss_composition', report['resources'])
            self.assertEqual(report['runs']['candidate'][0]['host_swap_io'],
                             dict(in_pages=15, out_pages=10, sampled_s=2.5))
            self.assertEqual(report['runs']['candidate'][0]['host_memory_pressure'],
                             dict(some_ms=15, full_ms=2.5, sampled_s=2.5))
            self.assertEqual(report['runs']['candidate'][0]['host_cpu_pressure'],
                             dict(some_ms=1.5, sampled_s=2.5))
            self.assertEqual(report['runs']['candidate'][0]['host_io_pressure'],
                             dict(some_ms=.15, full_ms=.025, sampled_s=2.5))
            for resource in ('memory', 'cpu', 'io'):
                self.assertNotIn(f'host_{resource}_pressure', report['resources'])
            self.assertEqual(report['runs']['candidate'][0]['engine_page_faults'],
                             dict(minor=60, major=5, sampled_s=2.5))
            self.assertNotIn('engine_page_faults', report['resources'])

    def test_timeline_excludes_only_the_interval_that_precedes_first_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            present, resources = self.matched_capture(Path(tmp), 0, fast=False)
            rows = present.read_text().splitlines()
            added_ns = 0
            for offset in range(1, len(rows)):
                row = rows[offset].split(',')
                if offset == 1:
                    row[1] = '500'  # Before the window; no preceding timestamp to check.
                elif offset in (2, 201):
                    value = 45 if offset == 2 else 250
                    row[1] = str(value)
                    added_ns += (value - 20) * 1_000_000
                row[5] = str(int(row[5]) + added_ns)
                rows[offset] = ','.join(row)
            present.write_text('\n'.join(rows) + '\n')
            # Standalone per-row analysis keeps its original meaning.
            standalone = metrics.present_stats(present, 10, 210)
            self.assertEqual((standalone['frames'], standalone['worst_ms'], standalone['over_200ms']),
                             (201, 500, 2))
            paired = metrics.timeline(present, resources, 10, 210, .75)['present']
            self.assertEqual((paired['selected_frame_count'], paired['frames']), (201, 200))
            self.assertEqual((paired['worst_ms'], paired['over_200ms']), (250, 1))
            standalone_slow = standalone['frame_budget_streaks']['30fps']
            paired_slow = paired['frame_budget_streaks']['30fps']
            self.assertEqual((standalone_slow['over_budget'], standalone_slow['longest_streak']), (3, 2))
            self.assertEqual((paired_slow['over_budget'], paired_slow['longest_streak']), (2, 1))
            self.assertAlmostEqual(standalone_slow['over_budget_excess_ms'] -
                                   paired_slow['over_budget_excess_ms'], 500 - 1000 / 30)
            self.assertEqual(paired_slow['longest_slow_span_ms'], 250)
            self.assertEqual(paired['interval_scope'], 'between_selected_markers')
            with self.assertRaisesRegex(ValueError, 'at least two frames'):
                metrics.timeline(present, resources, 10, 10, .75)
            # The first marker is still mandatory and its ring counters still apply.
            invalid = rows.copy()
            row = invalid[1].split(',')
            row[4] = '1'
            invalid[1] = ','.join(row)
            present.write_text('\n'.join(invalid) + '\n')
            with self.assertRaisesRegex(ValueError, 'ring counters changed or reset'):
                metrics.timeline(present, resources, 10, 210, .75)

    def test_timeline_rejects_present_intervals_that_disagree_with_clock(self):
        with tempfile.TemporaryDirectory() as tmp:
            present, resources = self.matched_capture(Path(tmp), 0, fast=False)
            original = present.read_text().splitlines()
            for offset, reported in ((2, '25.000001'), (100, '250'), (201, '26')):
                with self.subTest(offset=offset, reported=reported):
                    rows = original.copy()
                    fields = rows[offset].split(',')
                    fields[1] = reported
                    rows[offset] = ','.join(fields)
                    present.write_text('\n'.join(rows) + '\n')
                    with self.assertRaisesRegex(ValueError, f'monotonic clock at frame {offset + 9}'):
                        metrics.timeline(present, resources, 10, 210, .75)
            rows = original.copy()
            fields = rows[2].split(',')
            fields[1] = '25'
            rows[2] = ','.join(fields)
            present.write_text('\n'.join(rows) + '\n')
            self.assertEqual(metrics.timeline(present, resources, 10, 210, .75)['present']['worst_ms'], 20)

    def test_timeline_pacing_uses_marker_differences_not_legacy_csv_skew(self):
        with tempfile.TemporaryDirectory() as tmp:
            present, resources = self.matched_capture(Path(tmp), 0, fast=False)
            rows = present.read_text().splitlines()
            markers = ((35, 31), (31, 35), (33, 37))
            cumulative_shift = 0
            for offset in range(2, len(rows)):
                fields = rows[offset].split(',')
                if offset - 2 < len(markers):
                    reported, actual = markers[offset - 2]
                    fields[1] = str(reported)
                    cumulative_shift += (actual - 20) * 1_000_000
                fields[5] = str(int(fields[5]) + cumulative_shift)
                rows[offset] = ','.join(fields)
            present.write_text('\n'.join(rows) + '\n')
            paired = metrics.timeline(present, resources, 10, 210, .75)['present']
            standalone = metrics.present_stats(present, 10, 210)
            self.assertEqual((paired['worst_ms'], standalone['worst_ms']), (37, 35))
            budget = paired['frame_budget_streaks']['30fps']
            self.assertEqual((budget['over_budget'], budget['longest_streak'],
                              budget['longest_slow_span_ms']), (2, 2, 72))
            self.assertEqual(standalone['frame_budget_streaks']['30fps']['over_budget'], 1)

            for invalid in ('nan', 'inf', '0', '-1'):
                with self.subTest(invalid=invalid):
                    fields = rows[2].split(',')
                    fields[1] = invalid
                    present.write_text('\n'.join(rows[:2] + [','.join(fields)] + rows[3:]) + '\n')
                    with self.assertRaisesRegex(ValueError, 'positive finite milliseconds'):
                        metrics.timeline(present, resources, 10, 210, .75)

    def test_compare_timeline_cli_accepts_independent_replay_marker_ranges(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = [self.matched_capture(root, i, fast=i >= 3) for i in range(6)]
            ranges = [(20, 130), (30, 140), (45, 155), (31, 170), (38, 177), (51, 190)]
            cmd = [sys.executable, str(script), 'compare-timeline', '--max-gap', '.75']
            for i, ((present, resources), (first, last)) in enumerate(zip(paths, ranges)):
                # A prior spike on the first marker row is outside the measured intervals.
                rows = present.read_text().splitlines()
                first_row = first - 10 + 1
                cells = rows[first_row].split(',')
                cells[1] = '550'
                rows[first_row] = ','.join(cells)
                present.write_text('\n'.join(rows) + '\n')
                flag = '--candidate-window' if i >= 3 else '--baseline-window'
                cmd += [flag, str(present), str(resources), str(first), str(last)]
            report = json.loads(subprocess.check_output(cmd, text=True))
            self.assertNotIn('frame_range', report)
            runs = report['runs']['baseline'] + report['runs']['candidate']
            self.assertEqual([r['frame_range'] for r in runs], [list(row) for row in ranges])
            self.assertEqual([r['frame_count'] for r in runs], [111]*3 + [140]*3)
            self.assertEqual([r['pacing_interval_count'] for r in runs], [110]*3 + [139]*3)
            self.assertEqual(report['pacing']['metrics']['worst_ms']['baseline_median'], 20)
            self.assertEqual(report['pacing']['metrics']['p99_ms']['candidate_median'], 16)
            self.assertEqual(report['resources']['peak_pss_kib']['delta_kib'], -1000)
            self.assertFalse(report['pacing']['m3_certified'])
            mixed = subprocess.run(cmd + ['--first', '20', '--last', '130'], capture_output=True, text=True)
            self.assertNotEqual(mixed.returncode, 0)
            self.assertIn('without a shared range', mixed.stderr)

    @staticmethod
    def record_texture_batch(path, mib):
        rows = path.read_text().splitlines()
        path.write_text(rows[0] + ',texture_batch_mib\n'
                        + ''.join(f'{row},{mib}\n' for row in rows[1:]))

    def test_executable_metadata_changes_with_file_and_handles_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp)
            pid = proc / '10'
            pid.mkdir()
            self.assertIsNone(metrics.linux_executable_signature(10, proc))
            binary = proc / 'fixture'
            binary.write_text('one')
            (pid / 'exe').symlink_to(binary)
            known = metrics.linux_executable_signature(10, proc)
            self.assertEqual(metrics.linux_executable_signature(10, proc), known)
            binary.write_text('changed size')
            self.assertNotEqual(metrics.linux_executable_signature(10, proc), known)

    def test_texture_ab_executable_identity_and_historical_logs(self):
        def annotate(path, fingerprints):
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            for index, row in enumerate(rows):
                row['linux_boot_fingerprint'] = 'b' * 64
                row['linux_executable_fingerprint'] = fingerprints[index % len(fingerprints)]
            path.write_text(''.join(json.dumps(row) + '\n' for row in rows))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = [self.matched_capture(root, i, fast=False) for i in range(3)]
            b = [self.matched_capture(root, i, fast=True) for i in range(3, 6)]
            for group, mib in ((a, 0), (b, 32)):
                for present, resources in group:
                    self.record_texture_batch(present, mib)
                    annotate(resources, ['a' * 64])
            def ab():
                return metrics.compare_timeline(a, b, 10, 210, .75, texture_batch_mib=32)['linux_executable']
            self.assertTrue(ab()['all_samples_matched'])
            annotate(b[-1][1], [None])
            self.assertFalse(ab()['all_samples_matched'])
            self.assertEqual(ab()['runs_with_complete_metadata'], 5)
            annotate(b[-1][1], ['c' * 64])
            with self.assertRaisesRegex(ValueError, 'executable differs between runs'):
                ab()
            self.assertEqual(metrics.compare_timeline(a, b, 10, 210, .75)['linux_executable']['distinct_known_executables'], 2)
            annotate(b[-1][1], ['a' * 64, 'c' * 64])
            with self.assertRaisesRegex(ValueError, 'executable differs within the capture window'):
                ab()

    def test_compare_timeline_checks_effective_texture_batch_in_all_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = [self.matched_capture(root, i, fast=False) for i in range(3)]
            b = [self.matched_capture(root, i, fast=True) for i in range(3, 6)]
            for present, _ in a:
                self.record_texture_batch(present, 0)
            for present, _ in b[:2]:
                self.record_texture_batch(present, 32)
            with self.assertRaisesRegex(ValueError, 'candidate capture has no texture_batch_mib'):
                metrics.compare_timeline(a, b, 10, 210, .75, texture_batch_mib=32)
            # Old logs still work in ordinary comparisons.
            self.assertIsNone(metrics.compare_timeline(a, b, 10, 210, .75)['runs']['candidate'][2]['texture_batch_mib'])
            self.record_texture_batch(b[2][0], 16)
            with self.assertRaisesRegex(ValueError, 'candidate expected texture_batch_mib=32, got 16'):
                metrics.compare_timeline(a, b, 10, 210, .75, texture_batch_mib=32)
            b[2][0].write_text(b[2][0].read_text().replace(',16\n', ',32\n'))
            with self.assertRaisesRegex(ValueError, 'expected candidate texture batch target'):
                metrics.compare_timeline(a, b, 10, 210, .75, texture_batch_mib=0)
            a[2][0].write_text(a[2][0].read_text().replace(',0\n', ',1\n'))
            with self.assertRaisesRegex(ValueError, 'baseline expected texture_batch_mib=0, got 1'):
                metrics.compare_timeline(a, b, 10, 210, .75, texture_batch_mib=32)
            a[2][0].write_text(a[2][0].read_text().replace(',1\n', ',0\n'))
            for shared in (True, False):
                cmd = [sys.executable, str(script), 'compare-timeline', '--max-gap', '.75',
                       '--expect-texture-batch-mib', '32']
                if shared:
                    cmd += ['--first', '10', '--last', '210']
                for label, group in (('baseline', a), ('candidate', b)):
                    for present, resources in group:
                        cmd += [f'--{label}' if shared else f'--{label}-window', str(present), str(resources)]
                        if not shared:
                            cmd += ['20', '160']
                report = json.loads(subprocess.check_output(cmd, text=True))
                self.assertEqual([r['texture_batch_mib'] for r in report['runs']['baseline']], [0]*3)
                self.assertEqual([r['texture_batch_mib'] for r in report['runs']['candidate']], [32]*3)

    def test_present_texture_batch_refuses_invalid_or_changing_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'present.csv'
            header = 'frame,interval_ms,ring_used_bytes,ring_capacity_bytes,ring_overflows,texture_batch_mib\n'
            for raw, message in (('', 'missing or invalid'), ('NaN', 'missing or invalid'),
                                 ('513', 'outside'), ('64', 'changed')):
                path.write_text(header + '10,16,2,64,0,32\n' + f'11,16,2,64,0,{raw}\n')
                with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, message):
                    metrics.present_stats(path, 10, 11)
                self.assertEqual(metrics.present_stats(path, 10, 10)['texture_batch_mib'], 32)

    def test_present_batch_activity_reports_counts_before_marker_separately(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'present.csv'
            header = ('frame,interval_ms,ring_used_bytes,ring_capacity_bytes,ring_overflows,'
                      'texture_batch_mib,texture_batch_splits,texture_batch_oversized\n')
            rows = ['9,16,2,64,0,32,1,0', '10,16,2,64,0,32,3,2',
                    '11,16,2,64,0,32,3,3', '12,16,2,64,0,32,7,3']
            path.write_text(header + '\n'.join(rows) + '\n')
            self.assertEqual(metrics.present_stats(path, 10, 12)['texture_batch_activity'], {
                'splits': {'at_first_frame': 3, 'additional': 4},
                'oversized': {'at_first_frame': 2, 'additional': 1},
            })
            for last, message in (('12,16,2,64,0,32,2,3', 'splits reset'),
                                  ('12,16,2,64,0,32,4,1', 'oversized reset'),
                                  ('12,16,2,64,0,32,4,', 'invalid texture_batch_oversized')):
                path.write_text(header + '\n'.join(rows[:-1] + [last]) + '\n')
                with self.assertRaisesRegex(ValueError, message):
                    metrics.present_stats(path, 10, 12)
            path.write_text(header + '10,16,2,64,0,0,1,0\n')
            with self.assertRaisesRegex(ValueError, 'must be zero'):
                metrics.present_stats(path, 10, 10)
            path.write_text(header.replace('texture_batch_mib,', '') + '10,16,2,64,0,1,0\n')
            with self.assertRaisesRegex(ValueError, 'counters require texture_batch_mib'):
                metrics.present_stats(path, 10, 10)

    def test_texture_deferral_deltas_include_target_off_and_reject_bad_counters(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'present.csv'
            basic = ('frame,interval_ms,ring_used_bytes,ring_capacity_bytes,ring_overflows,'
                     'texture_batch_mib,texture_batch_splits,texture_batch_oversized')
            fields = ',texture_prefetch_deferred_bursts,texture_deferred_skipped_draws'
            head = basic + fields + '\n'
            rows = ['9,16,2,64,0,0,0,0,1,1', '10,16,2,64,0,0,0,0,2,4',
                    '11,16,2,64,0,0,0,0,2,5', '12,16,2,64,0,0,0,0,3,8']
            path.write_text(head + '\n'.join(rows) + '\n')
            report = metrics.present_stats(path, 10, 12)
            self.assertEqual(report['texture_deferral'], dict(
                prefetch_bursts=dict(at_first_frame=2, additional=1),
                skipped_draws=dict(at_first_frame=4, additional=4)))
            self.assertEqual(report['texture_batch_activity']['splits']['additional'], 0)
            self.assertEqual(metrics.present_stats(path, 10, 10)['texture_deferral']['skipped_draws'],
                             dict(at_first_frame=4, additional=0))
            for values, error in (('1,8', 'deferred_bursts reset'),
                                  ('3,2', 'skipped_draws reset'),
                                  ('3,-1', 'invalid texture_deferred_skipped_draws'),
                                  ('3,', 'invalid texture_deferred_skipped_draws')):
                path.write_text(head + '\n'.join(rows[:-1] + ['12,16,2,64,0,0,0,0,' + values]) + '\n')
                with self.subTest(values=values), self.assertRaisesRegex(ValueError, error):
                    metrics.present_stats(path, 10, 12)
            path.write_text(basic + fields.rsplit(',', 1)[0] + '\n10,16,2,64,0,0,0,0,2\n')
            with self.assertRaisesRegex(ValueError, 'incomplete texture deferral columns'):
                metrics.present_stats(path, 10, 10)

    def test_compare_timeline_keeps_texture_deferrals_as_per_run_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pairs = [self.matched_capture(root, i, fast=i >= 3) for i in range(6)]
            for i, (present, _) in enumerate(pairs):
                self.record_texture_batch(present, 0 if i < 3 else 32)
                if i == 5:
                    continue  # Older logs are unknown, not an observed zero.
                header, *rows = present.read_text().splitlines()
                lines = [header + ',texture_prefetch_deferred_bursts,texture_deferred_skipped_draws']
                lines.extend(f'{row},{int(n >= 20)+int(n >= 40)},{i+n//20}'
                             for n, row in enumerate(rows))
                present.write_text('\n'.join(lines) + '\n')
            report = metrics.compare_timeline(pairs[:3], pairs[3:], 30, 130, .75, texture_batch_mib=32)
            left, right = report['runs']['baseline'], report['runs']['candidate']
            self.assertEqual(left[0]['texture_deferral'], dict(
                prefetch_bursts=dict(at_first_frame=1, additional=1),
                skipped_draws=dict(at_first_frame=1, additional=5)))
            self.assertEqual(right[0]['texture_deferral']['skipped_draws'],
                             dict(at_first_frame=4, additional=5))
            self.assertIsNone(right[2]['texture_deferral'])
            self.assertNotIn('texture_deferral', report['resources'])
            self.assertNotIn('texture_deferral', report['pacing']['metrics'])

    def test_compare_timeline_windows_refuses_one_session_copied_with_new_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = [(*self.matched_capture(root, i, fast=False), 10, 110) for i in range(3)]
            b = [(*self.matched_capture(root, i, fast=True), 30, 160) for i in range(3, 5)]
            clone = (root/'copy.csv', root/'copy.jsonl')
            for dest, source in zip(clone, a[0][:2]):
                dest.write_bytes(source.read_bytes())
            with self.assertRaisesRegex(ValueError, 'duplicate present windows or engine sessions'):
                metrics.compare_timeline_windows(a, b + [(*clone, 111, 210)], .75)
            invalid = (*self.matched_capture(root, 5, fast=True), 211, 220)
            with self.assertRaisesRegex(ValueError, 'incomplete native frame range'):
                metrics.compare_timeline_windows(a, b + [invalid], .75)

    def test_compare_timeline_refuses_reused_runs_wrong_pid_overflow_and_changed_gpu(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = [self.matched_capture(root, i, fast=False) for i in range(3)]
            b = [self.matched_capture(root, i, fast=True) for i in range(3, 6)]
            with self.assertRaisesRegex(ValueError, 'three independent'):
                metrics.compare_timeline(a[:2], b, 10, 210, .75)
            with self.assertRaisesRegex(ValueError, 'duplicate capture'):
                metrics.compare_timeline(a, b[:2] + [a[0]], 10, 210, .75)
            clone = (root/'copy.csv', root/'copy.jsonl')
            for dest, source in zip(clone, a[0]):
                dest.write_bytes(source.read_bytes())
            with self.assertRaisesRegex(ValueError, 'duplicate present windows'):
                metrics.compare_timeline(a, b[:2] + [clone], 10, 210, .75)
            with self.assertRaisesRegex(ValueError, 'PID'):
                metrics.compare_timeline(a, b[:2] + [(b[2][0], clone[1])], 10, 210, .75)
            with self.assertRaisesRegex(ValueError, 'ring overflow'):
                metrics.compare_timeline(a, b[:2] + [self.matched_capture(root, 6, fast=True, overflows=1)],
                                         10, 210, .75)
            with self.assertRaisesRegex(ValueError, 'DRM device differs'):
                metrics.compare_timeline(a, b[:2] + [self.matched_capture(root, 7, fast=True, device='0000:01:00.0')],
                                         10, 210, .75, drm=('i915', None, 'drm-resident-memory'))

    def test_timeline_uses_same_process_monotonic_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            present = root / 'present.csv'
            start = 2_000_000_000
            frames = [(20+i, 20, 4, 1024, 0, start+i*20_000_000, 76) for i in range(151)]
            header = 'frame,interval_ms,ring_used_bytes,ring_capacity_bytes,ring_overflows,monotonic_ns,pid\n'
            def write_present(rows):
                present.write_text(header + ''.join(','.join(map(str, row)) + '\n' for row in rows))
            write_present(frames)
            resources = self.resource_file(root / 'resources.jsonl', 3000)
            samples = [json.loads(line) for line in resources.read_text().splitlines()]
            for i, row in enumerate(samples):
                row['monotonic_ns'] = 1_500_000_000 + i * 1_000_000_000
                row['engine_cpu'] = dict(pid=76, start_ticks=100, ticks=100*i, ticks_per_second=100)
                row['elapsed_s'] += 90  # not the frame timebase
                row['gpu'] = {'clients': [dict(driver='i915', device='0000:00:02.0', client_id='2',
                                               owners=[{'pid': 76}],
                                               counters={'drm-resident-memory': f'{i} MiB'})]}
            def write_resources(rows):
                resources.write_text(''.join(json.dumps(row) + '\n' for row in rows))
            write_resources(samples)
            report = metrics.timeline(present, resources, 20, 170, 1.2)
            self.assertEqual(report['resource_window_s'], 3)
            self.assertEqual(report['resources']['samples'], 3)
            self.assertEqual(report['resources']['peak_pss_kib'], 3003)
            self.assertEqual(report['resources']['engine_cpu_avg_cores'], 1)
            interval = report['resources']['engine_cpu_per_present']
            # Both bounds are exactly on a present, but only the end counts.
            self.assertEqual(interval['completed_intervals'], 100)
            self.assertEqual(interval['sampled_cpu_ms'], 2000)
            self.assertEqual(interval['cpu_ms_per_completion'], 20)
            self.assertAlmostEqual(interval['sampled_window_share'], 2 / 3)
            self.assertEqual(report['present']['p99_ms'], 20)
            drm = ('i915', None, 'drm-resident-memory')
            report = metrics.timeline(present, resources, 20, 170, 1.2, drm=drm)
            self.assertEqual(report['resources']['drm_memory']['median_bytes'], 2*1024**2)
            self.assertEqual(report['resources']['drm_memory']['peak_bytes'], 3*1024**2)
            changed_client = samples[2]['gpu']['clients'][0] | {'client_id': '4'}
            different = samples[2] | {'gpu': {'clients': [changed_client]}}
            write_resources(samples[:2] + [different] + samples[3:])
            with self.assertRaisesRegex(ValueError, 'DRM client changed'):
                metrics.timeline(present, resources, 20, 170, 1.2, drm=drm)
            wrong = samples[1] | {'engine_cpu': samples[1]['engine_cpu'] | {'pid': 77}}
            write_resources(samples[:1] + [wrong] + samples[2:])
            with self.assertRaisesRegex(ValueError, 'different engine PIDs'):
                metrics.timeline(present, resources, 20, 170, 1.2)
            write_resources(samples[:2])
            with self.assertRaisesRegex(ValueError, 'incomplete capture window'):
                metrics.timeline(present, resources, 20, 170, 1.2)
            write_resources(samples)
            write_present(frames[:1] + [frames[1][:5] + (start, 76)] + frames[2:])
            with self.assertRaisesRegex(ValueError, 'present timestamp reset'):
                metrics.timeline(present, resources, 20, 170, 1.2)

    def test_gpu_memory_uses_one_engine_client_and_normalizes_units(self):
        engine = dict(driver='i915', device='0000:00:02.0', client_id='7',
                      owners=[{'pid': 76, 'fd': '3'}, {'pid': 76, 'fd': '5'}],
                      counters={'drm-resident-memory': '1024 KiB', 'drm-total-memory': '2 MiB'})
        other = engine | {'device': '0000:00:03.0', 'client_id': '8'}
        row = {'engine_cpu': {'pid': 76}, 'gpu': {'clients': [engine, other]}}
        with self.assertRaisesRegex(ValueError, 'found 2'):
            metrics.drm_client(row, 'i915', None)
        client = metrics.drm_client(row, 'i915', engine['device'])
        self.assertIs(client, engine)
        counters = client['counters']
        self.assertEqual(metrics.drm_memory_value(counters, 'drm-resident-memory'), 1024**2)
        self.assertEqual(metrics.drm_memory_value(counters, 'drm-total-memory'), 2*1024**2)
        counters['drm-resident-memory'] = '0'
        self.assertEqual(metrics.drm_memory_value(counters, 'drm-resident-memory'), 0)
        counters['drm-resident-memory'] = '10 ms'
        with self.assertRaisesRegex(ValueError, 'invalid units'):
            metrics.drm_memory_value(counters, 'drm-resident-memory')
        with self.assertRaisesRegex(ValueError, 'did not report'):
            metrics.drm_memory_value(counters, 'drm-shared-memory')

    @staticmethod
    def write_drm_engine(path, readings, capacity=None):
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        for row, reading in zip(rows, readings):
            counters = row['gpu']['clients'][0]['counters']
            if reading is None:
                counters.pop('drm-engine-render', None)
            else:
                counters['drm-engine-render'] = reading
            if capacity is not None:
                counters['drm-engine-capacity-render'] = capacity
        path.write_text(''.join(json.dumps(row) + '\n' for row in rows))

    def test_drm_engine_busy_uses_capacity_and_keeps_high_water_during_dips(self):
        with tempfile.TemporaryDirectory() as tmp:
            present, resources = self.matched_capture(Path(tmp), 0, fast=False)
            readings = [f'{i*500_000_000} ns' for i in range(11)]
            readings[4] = '1100000000 ns'
            self.write_drm_engine(resources, readings, '2')
            engine = ('i915', None, 'drm-engine-render')
            memory = ('i915', None, 'drm-resident-memory')
            result = metrics.timeline(present, resources, 10, 210, .75, drm=memory, drm_engine=engine)['resources']
            report = result['drm_engine']
            self.assertEqual(result['drm_memory']['peak_bytes'], 96*1024**2)
            self.assertEqual(report['nonmonotonic_reads'], 1)
            self.assertEqual(report['busy_ns'], 3_500_000_000)
            self.assertEqual(report['capacity'], 2)
            self.assertAlmostEqual(report['avg_busy_pct_of_capacity'], 50)

    def test_drm_engine_refuses_missing_bad_units_and_zero_capacity(self):
        with tempfile.TemporaryDirectory() as tmp:
            present, resources = self.matched_capture(Path(tmp), 0, fast=False)
            engine = ('i915', None, 'drm-engine-render')
            def run():
                return metrics.timeline(present, resources, 10, 210, .75, drm_engine=engine)
            with self.assertRaisesRegex(ValueError, 'did not report drm-engine-render'):
                run()
            for value in ('1000 us', '-1 ns', '4 ns more'):
                self.write_drm_engine(resources, [value]*11)
                with self.assertRaisesRegex(ValueError, 'invalid nanoseconds'):
                    run()
            self.write_drm_engine(resources, ['5 ns']*11)
            self.assertEqual(run()['resources']['drm_engine']['capacity'], 1)
            self.assertEqual(run()['resources']['drm_engine']['avg_busy_pct_of_capacity'], 0)
            self.write_drm_engine(resources, ['5 ns']*11, '0')
            with self.assertRaisesRegex(ValueError, 'invalid zero capacity'):
                run()

    def test_drm_engine_cli_repeats_report_busy_without_ranking_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pairs = [self.matched_capture(root, i, fast=i >= 3) for i in range(6)]
            cmd = [sys.executable, str(script), 'compare-timeline', '--first', '10', '--last', '210',
                   '--max-gap', '.75', '--drm-driver', 'i915', '--drm-engine', 'drm-engine-render']
            for i, (present, resources) in enumerate(pairs):
                step = 250_000_000 if i >= 3 else 400_000_000
                self.write_drm_engine(resources, [f'{j*step} ns' for j in range(11)])
                cmd += ['--candidate' if i >= 3 else '--baseline', str(present), str(resources)]
            summary = json.loads(subprocess.check_output(cmd, text=True))
            self.assertEqual(summary['drm_engine_counter'], 'drm-engine-render')
            self.assertIsNone(summary['drm_memory_counter'])
            for label, expected in (('baseline', 80), ('candidate', 50)):
                for run in summary['runs'][label]:
                    self.assertAlmostEqual(run['drm_engine']['avg_busy_pct_of_capacity'], expected)
            self.assertNotIn('drm_engine', summary['resources'])
            self.write_drm_engine(pairs[5][1], ['5 ns']*11, '2')
            bad = subprocess.run(cmd, capture_output=True, text=True)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn('device or capacity differs between runs', bad.stderr)

    def present_file(self, root, rows):
        file = root / 'present.csv'
        file.write_text('frame,interval_ms,ring_used_bytes,ring_capacity_bytes,ring_overflows\n'
                        + ''.join(','.join(map(str, row)) + '\n' for row in rows))
        return file

    def test_cpu_per_present_without_completions_and_with_boundary_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            present = root / 'present.csv'
            begin = 5_000_000_000
            end = begin + 1_000_000_000
            present.write_text(
                'frame,interval_ms,ring_used_bytes,ring_capacity_bytes,ring_overflows,monotonic_ns,pid\n'
                f'10,20,0,1024,0,{begin},76\n11,1000,0,1024,0,{end},76\n')
            resources = self.resource_file(root / 'resources.jsonl', 3000)
            rows = [json.loads(line) for line in resources.read_text().splitlines()][:4]
            for i, (row, offset) in enumerate(zip(rows, (0, 200_000_000, 400_000_000, 995_000_000))):
                row['monotonic_ns'] = begin + offset
                row['sample_ms'] = 10
                row['engine_cpu'] = dict(pid=76, start_ticks=10, ticks=20*i, ticks_per_second=100)
            resources.write_text(''.join(json.dumps(row) + '\n' for row in rows))
            usage = metrics.timeline(present, resources, 10, 11, .65)['resources']
            self.assertEqual(usage['boundary_samples_skipped'], 1)
            self.assertEqual(usage['engine_cpu_sampled_range_ns'], [begin, begin + 400_000_000])
            self.assertEqual(usage['engine_cpu_per_present'], dict(
                completed_intervals=0, sampled_cpu_ms=400, sampled_window_share=.4,
                cpu_ms_per_completion=None))

    def test_invalid_present_headers_and_record_width(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.present_file(Path(tmp), [(10, 20, 0, 1024, 0),
                                                 (11, 20, 0, 1024, 0)])
            header, *rows = path.read_text().splitlines()
            for column, value in (('ring_overflows', '0'), ('interval_ms', '20'), ('', '0')):
                with self.subTest(column=column):
                    path.write_text('\n'.join([header + ',' + column] +
                                              [row + ',' + value for row in rows]) + '\n')
                    with self.assertRaisesRegex(ValueError, 'duplicate or empty present column'):
                        metrics.present_stats(path, 10, 11)
            for tail in ('', ',,extra'):
                with self.subTest(tail=tail):
                    path.write_text(f'{header},optional\n{rows[0]},\n{rows[1]}{tail}\n')
                    with self.assertRaisesRegex(ValueError, 'wrong number of fields'):
                        metrics.present_stats(path, 10, 11)
            path.write_text(f'{header},optional\n{rows[0]},\n{rows[1]},\n')
            self.assertEqual(metrics.present_stats(path, 10, 11)['frames'], 2)

    def test_duplicate_resource_fields_at_top_level_and_in_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.resource_file(Path(tmp) / 'resources.jsonl', 3000)
            original = path.read_text()
            for key in ('elapsed_s', 'engine_cpu.pid'):
                with self.subTest(key=key):
                    rows = original.splitlines()
                    if key == 'elapsed_s':
                        rows[0] = rows[0].replace('{', '{"elapsed_s":-1,', 1)
                    else:
                        rows[0] = rows[0][:-1] + ',"engine_cpu":{"pid":99,"pid":76}}'
                    path.write_text('\n'.join(rows) + '\n')
                    with self.assertRaisesRegex(ValueError, 'duplicate resource field'):
                        metrics.resource_stats(path, 0, 5, 1.1)
            path.write_text(original)
            metrics.resource_stats(path, 0, 5, 1.1)

    def test_present_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = self.present_file(Path(tmp), [(5, 8, 10, 100, 1), (6, 16, 40, 100, 2),
                                               (7, 32, 50, 100, 3), (8, 8, 60, 100, 4)])
            r = metrics.present_stats(p, 6, 7)
            self.assertAlmostEqual(r['mean_fps'], 1000 / 24)
            self.assertAlmostEqual(r['low_1pct_fps'], 1000 / 32)
            self.assertEqual(r['peak_ring_used_bytes'], 50)
            self.assertEqual(r['additional_ring_overflows'], 1)
            self.assertEqual(r['ring_overflows_at_first_frame'], 2)

    def test_present_rejects_gaps_and_missing_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = self.present_file(Path(tmp), [(5, 16, 10, 100, 0), (7, 16, 10, 100, 0)])
            with self.assertRaisesRegex(ValueError, 'non-contiguous'):
                metrics.present_stats(p, 5, 7)
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                metrics.present_stats(p, 7, 8)

    def test_present_rejects_invalid_ring_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = self.present_file(Path(tmp), [(5, 16, 101, 100, 0)])
            with self.assertRaisesRegex(ValueError, 'invalid upload-ring'):
                metrics.present_stats(p, 5, 5)

    def test_present_rejects_counter_reset(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = self.present_file(Path(tmp), [(5, 16, 10, 100, 2), (6, 16, 10, 100, 1)])
            with self.assertRaisesRegex(ValueError, 'reset'):
                metrics.present_stats(p, 5, 6)

    def test_gpu_clients_deduplicate_shared_descriptors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for pid, parent in ((1, 0), (2, 1), (3, 0)):
                p = root / str(pid)
                (p / 'fdinfo').mkdir(parents=True)
                (p / 'stat').write_text(f'{pid} (proc) S {parent} 0')
            def drm(pid, fd, device, client, size):
                (root / str(pid) / 'fdinfo' / str(fd)).write_text(
                    f'drm-driver: i915\ndrm-pdev: {device}\ndrm-client-id: {client}\n'
                    f'drm-resident-memory: {size} KiB\ndrm-engine-render: 42 ns\n')
            drm(1, 4, '0000:00:02.0', 8, 100)
            drm(2, 5, '0000:00:02.0', 8, 101)
            drm(2, 6, '0000:00:03.0', 8, 300)
            drm(3, 7, '0000:00:02.0', 9, 500)
            for fd in range(20, 276):
                (root / f'1/fdinfo/{fd}').write_text('pos: 0\nflags: 02004002\nmnt_id: 19\nino: 7\n')
            # A DRM-looking value is not a DRM key.
            (root / '1/fdinfo/8').write_text('pos: 0\nname: drm-driver: i915\n')
            (root / '2/fdinfo/9').write_text('drm-driver: i915\n')
            (root / 'pressure').mkdir()
            (root / 'pressure/memory').write_text('some avg10=1.00 total=1000\n')
            result = metrics.gpu_sample(1, root)
            self.assertEqual(len(result['clients']), 2)
            first = result['clients'][0]
            self.assertEqual(len(first['owners']), 2)
            self.assertEqual(first['counters']['drm-resident-memory'], '101 KiB')
            self.assertEqual(first['counters']['drm-engine-render'], '42 ns')
            self.assertEqual(result['unidentifiable'], 1)
            self.assertEqual(result['system_pressure']['memory'], 'some avg10=1.00 total=1000')
            self.assertIsNone(result['system_pressure']['io'])

    def test_gpu_keeps_last_descriptor_counters_without_identity_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fdinfo = root / '17' / 'fdinfo'
            fdinfo.mkdir(parents=True)
            identity = 'drm-driver: amdgpu\ndrm-client-id: 7\n'
            (fdinfo / '2').write_text(identity + 'drm-engine-gfx: 25 ns\n')
            (fdinfo / '10').write_text(identity + 'drm-resident-vram: 64 KiB\n')
            (fdinfo / '3').write_text(identity + 'drm-pdev: 0000:11:00.0\n')
            result = metrics.gpu_sample(17, root, pids=[17])
            self.assertEqual(result['clients'], [
                dict(driver='amdgpu', device='', client_id='7',
                     owners=[dict(pid=17, fd='10'), dict(pid=17, fd='2')],
                     counters={'drm-engine-gfx': '25 ns'}),
                dict(driver='amdgpu', device='0000:11:00.0', client_id='7',
                     owners=[dict(pid=17, fd='3')], counters={}),
            ])
            self.assertEqual(result['unidentifiable'], 0)

    def test_gpu_reports_missing_fdinfo(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '1').mkdir()
            (root / '1/stat').write_text('1 (proc) S 0 0')
            result = metrics.gpu_sample(1, root)
            self.assertEqual(result['clients'], [])
            self.assertEqual(result['unreadable'], 1)

    def test_frame_budget_streaks_preserve_order_and_strict_threshold(self):
        a = [101, 101, 100, 16, 50, 50, 1000 / 30, 1000 / 60]
        b = [101, 16, 101, 50, 100, 1000 / 30, 50, 1000 / 60]
        first, second = map(metrics.frame_stats, (a, b))
        self.assertEqual((first['p95_ms'], first['p99_ms']), (second['p95_ms'], second['p99_ms']))
        self.assertEqual(first['frame_budget_streaks']['100ms'],
                         dict(over_budget=2, longest_streak=2, over_budget_excess_ms=2, longest_slow_span_ms=202))
        self.assertEqual(second['frame_budget_streaks']['100ms'],
                         dict(over_budget=2, longest_streak=1, over_budget_excess_ms=2, longest_slow_span_ms=101))
        for label, count in (('30fps', 5), ('60fps', 6)):
            streak = first['frame_budget_streaks'][label]
            self.assertEqual((streak['over_budget'], streak['longest_streak']), (count, 3))
            self.assertEqual(streak['longest_slow_span_ms'], 302)
        self.assertEqual(metrics.frame_stats([1000/60])['frame_budget_streaks']['60fps'],
                         dict(over_budget=0, longest_streak=0, over_budget_excess_ms=0, longest_slow_span_ms=0))

    def test_longest_slow_span_is_not_the_most_intervals(self):
        streak = metrics.frame_stats([35, 35, 35, 16, 180, 16])['frame_budget_streaks']['30fps']
        self.assertEqual(streak['longest_streak'], 3)
        self.assertEqual(streak['longest_slow_span_ms'], 180)
        self.assertAlmostEqual(streak['over_budget_excess_ms'], 285 - 4 * 1000 / 30)

    def test_frame_budget_comparison_keeps_legacy_unknown_and_does_not_rank(self):
        def run(values):
            return dict(metrics.frame_stats(values), additional_ring_overflows=0,
                        ring_overflows_at_first_frame=0)
        a = run([16, 40, 40, 16, 16])
        b = run([16, 40, 16, 40, 16, 16])
        legacy = dict(a)
        del legacy['frame_budget_streaks']
        counts_only = dict(a, frame_budget_streaks={
            label: {key: item[key] for key in ('over_budget', 'longest_streak')}
            for label, item in a['frame_budget_streaks'].items()})
        report = metrics.compare_runs([a, legacy, counts_only], [b]*3)
        streaks = report['frame_budget_streaks']
        self.assertIsNone(streaks['baseline'][1])
        first = streaks['baseline'][0]['30fps']
        self.assertEqual((first['over_budget'], first['longest_streak'], first['over_budget_pct']), (2, 2, 40))
        self.assertEqual(first['longest_slow_span_ms'], 80)
        self.assertAlmostEqual(first['over_budget_excess_ms'], 80 - 2 * 1000 / 30)
        self.assertIsNone(streaks['baseline'][2]['30fps']['longest_slow_span_ms'])
        self.assertIsNone(streaks['baseline'][2]['30fps']['over_budget_excess_ms'])
        self.assertAlmostEqual(streaks['candidate'][0]['30fps']['over_budget_pct'], 100/3)
        self.assertEqual(streaks['candidate'][0]['30fps']['longest_streak'], 1)
        self.assertNotIn('frame_budget_streaks', report['metrics'])
        for count, longest in ((True, 1), (1, 2), (7, 2), (2, 0), (5, 1)):
            with self.subTest(count=count, longest=longest):
                malformed = dict(b['frame_budget_streaks'], **{'30fps': dict(over_budget=count, longest_streak=longest)})
                with self.assertRaisesRegex(ValueError, 'frame budget streak'):
                    metrics.compare_runs([a]*3, [b, b, dict(b, frame_budget_streaks=malformed)])

    def test_comparison_rejects_invalid_slow_time(self):
        run = dict(metrics.frame_stats([16, 40, 50, 16]), additional_ring_overflows=0,
                   ring_overflows_at_first_frame=0)
        for label, fragment in (
            ('30fps', dict(over_budget_excess_ms=True)),
            ('30fps', dict(over_budget_excess_ms=float('nan'))),
            ('30fps', dict(longest_slow_span_ms=float('inf'))),
            ('30fps', dict(over_budget_excess_ms=-1)),
            ('30fps', dict(longest_slow_span_ms=0)),
            ('30fps', dict(longest_slow_span_ms=None)),
            ('100ms', dict(over_budget_excess_ms=1)),
        ):
            with self.subTest(label=label, fragment=fragment):
                budgets = dict(run['frame_budget_streaks'])
                budgets[label] = dict(budgets[label], **fragment)
                bad = dict(run, frame_budget_streaks=budgets)
                with self.assertRaisesRegex(ValueError, 'frame budget timing'):
                    metrics.compare_runs([run] * 3, [run, run, bad])

    def test_compare_repetitions(self):
        def run(fps):
            return dict(mean_fps=fps, low_1pct_fps=fps * .8, worst_ms=1000 / fps,
                        frames=100, over_200ms=0, additional_ring_overflows=0,
                        ring_overflows_at_first_frame=0)
        a = [run(x) for x in (29, 30, 31)]
        b = [run(x) for x in (33, 34, 35)]
        result = metrics.compare_runs(a, b)
        self.assertEqual(result['metrics']['mean_fps']['screen'], 'improved')
        self.assertAlmostEqual(result['metrics']['mean_fps']['delta_percent'], 100 * 4 / 30)
        self.assertEqual(result['metrics']['worst_ms']['screen'], 'improved')
        self.assertFalse(result['m3_certified'])
        self.assertEqual(metrics.compare_runs(a, a)['metrics']['mean_fps']['screen'], 'overlap')
        self.assertEqual(metrics.compare_runs(b, a)['metrics']['mean_fps']['screen'], 'regressed')

    def test_compare_native_frame_percentiles(self):
        def run(p95, p99):
            return dict(mean_fps=30, low_1pct_fps=24, worst_ms=100, frames=200,
                        over_200ms=0, additional_ring_overflows=0,
                        ring_overflows_at_first_frame=0, p95_ms=p95, p99_ms=p99)
        a = [run(40 + i, 70 + i) for i in range(3)]
        b = [run(30 + i, 52 + i) for i in range(3)]
        result = metrics.compare_runs(a, b)
        self.assertEqual(result['metrics']['p95_ms']['screen'], 'improved')
        self.assertEqual(result['metrics']['p99_ms']['baseline_median'], 71)
        self.assertEqual(result['metrics']['p99_ms']['candidate_median'], 53)
        self.assertLess(result['metrics']['p99_ms']['delta_percent'], 0)
        self.assertFalse(result['m3_certified'])
        self.assertEqual(metrics.compare_runs(b, a)['metrics']['p99_ms']['screen'], 'regressed')
        incomplete = dict(b[-1])
        del incomplete['p99_ms']
        with self.assertRaisesRegex(ValueError, 'missing p99_ms'):
            metrics.compare_runs(a, b[:-1] + [incomplete])
        with self.assertRaisesRegex(ValueError, 'percentile ordering'):
            metrics.compare_runs(a, b[:-1] + [dict(b[-1], p99_ms=110)])
        with self.assertRaisesRegex(ValueError, 'invalid p95_ms'):
            metrics.compare_runs(a, b[:-1] + [dict(b[-1], p95_ms=True)])

    def test_compare_rejects_inadequate_or_invalid_runs(self):
        run = dict(mean_fps=30, low_1pct_fps=24, worst_ms=50, frames=100,
                   over_200ms=0, additional_ring_overflows=0, ring_overflows_at_first_frame=0)
        with self.assertRaisesRegex(ValueError, 'three'):
            metrics.compare_runs([run], [run] * 3)
        with self.assertRaisesRegex(ValueError, 'overflow'):
            metrics.compare_runs([run] * 3, [dict(run, additional_ring_overflows=1)] * 3)
        with self.assertRaisesRegex(ValueError, 'invalid'):
            metrics.compare_runs([run] * 3, [dict(run, mean_fps=float('nan'))] * 3)

    @unittest.skipUnless(Path('/proc/self/smaps_rollup').exists(), 'Linux procfs required')
    def test_live(self):
        result = metrics.sample(os.getpid())
        self.assertGreater(result['pss_kib'], 0)
        self.assertGreaterEqual(result['processes'], 1)


if __name__ == '__main__':
    unittest.main()
