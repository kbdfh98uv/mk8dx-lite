#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Apply the renderer-only hunks to their original added source and test the exact worker helper."""
from pathlib import Path
import os
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RENDERER = 'src/suyu_cmd/native_gpu/vk_shadow_backend.cpp'
HEADER = 'src/suyu_cmd/native_gpu/low_spec_parallel.h'


def section(patch, name):
    start = patch.index(f'diff --git a/{name} b/{name}\n')
    end = patch.find('\ndiff --git ', start + 1)
    return patch[start:] if end < 0 else patch[start:end + 1]


def main():
    patches = ROOT / 'patches/suyu'
    original = section((patches / '0001-static-explicit-content-and-dlc.patch').read_text(), RENDERER)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # The original patch adds this entire source file. Real git apply checks
        # the syntax and context of the subsequent patches, not a substring test.
        def apply(name, data):
            path = root / name
            path.write_text(data)
            subprocess.run(['git', 'apply', '--check', str(path)], cwd=root, check=True)
            subprocess.run(['git', 'apply', str(path)], cwd=root, check=True)

        apply('base.patch', original)
        # The original second patch must not change this file before our edits.
        second = (patches / '0002-host-hooks-and-nvn-trace.patch').read_text()
        assert f'diff --git a/{RENDERER} b/{RENDERER}\n' not in second
        apply('telemetry.patch', (patches / '0003-low-spec-present-telemetry.patch').read_text())
        apply('workers.patch', (patches / '0004-low-spec-render-workers.patch').read_text())
        apply('affinity-budget.patch', (patches / '0056-low-spec-affinity-budget.patch').read_text())
        apply('membership.patch', (patches / '0005-low-spec-render-membership.patch').read_text())
        apply('keys.patch', (patches / '0006-low-spec-render-keys.patch').read_text())
        apply('texture-lifetime.patch', (patches / '0007-low-spec-texture-lifetime.patch').read_text())
        apply('pipeline-layout.patch', (patches / '0008-low-spec-pipeline-layout.patch').read_text())
        apply('pipeline-state.patch', (patches / '0009-low-spec-pipeline-state.patch').read_text())
        apply('shader-storage.patch', (patches / '0010-low-spec-shader-storage.patch').read_text())
        apply('index-scratch.patch', (patches / '0011-low-spec-index-scratch.patch').read_text())
        apply('index-sse2.patch', (patches / '0012-low-spec-index-sse2.patch').read_text())
        apply('pipeline-bind.patch', (patches / '0013-low-spec-pipeline-bind.patch').read_text())
        apply('descriptor-bind.patch', (patches / '0014-low-spec-descriptor-bind.patch').read_text())
        apply('dynamic-state.patch', (patches / '0015-low-spec-dynamic-state.patch').read_text())
        apply('linear-transfer.patch', (patches / '0016-low-spec-linear-transfer.patch').read_text())
        apply('memory-bounds.patch', (patches / '0017-low-spec-memory-bounds.patch').read_text())
        apply('worker-budget.patch', (patches / '0018-low-spec-worker-budget.patch').read_text())
        apply('copy-worker-fallback.patch', (patches / '0019-low-spec-copy-worker-fallback.patch').read_text())
        apply('index-accumulators.patch', (patches / '0032-low-spec-index-accumulators.patch').read_text())
        apply('pitched-row-reuse.patch', (patches / '0033-low-spec-pitched-row-reuse.patch').read_text())
        apply('staging-lifetime.patch', (patches / '0034-low-spec-staging-lifetime.patch').read_text())
        apply('texture-output-size.patch', (patches / '0035-low-spec-texture-output-size.patch').read_text())
        apply('texture-input-prefill.patch', (patches / '0036-low-spec-texture-input-prefill.patch').read_text())
        apply('pipeline-cache-io.patch', (patches / '0037-low-spec-pipeline-cache-io.patch').read_text())
        apply('prefetch-batch-reuse.patch', (patches / '0038-low-spec-prefetch-batch-reuse.patch').read_text())
        apply('texture-id-bitmap.patch', (patches / '0039-low-spec-texture-id-bitmap.patch').read_text())
        apply('vertex-layout-cache.patch', (patches / '0040-low-spec-vertex-layout-cache.patch').read_text())
        apply('pipeline-prebuild-settle.patch', (patches / '0041-low-spec-pipeline-prebuild-settle.patch').read_text())
        apply('readonly-upload-reuse.patch', (patches / '0042-low-spec-readonly-upload-reuse.patch').read_text())
        apply('descriptor-sync-reuse.patch', (patches / '0043-low-spec-descriptor-sync-reuse.patch').read_text())
        apply('image-init-and-cache.patch', (patches / '0044-low-spec-image-init-and-cache.patch').read_text())
        apply('full-present-write.patch', (patches / '0045-low-spec-full-present-write.patch').read_text())
        apply('shader-module-reuse.patch', (patches / '0047-low-spec-shader-module-reuse.patch').read_text())
        apply('phase18-platform-base.patch', section((patches / '0001-static-explicit-content-and-dlc.patch').read_text(), 'src/suyu_cmd/kr_platform.h'))
        apply('phase18.patch', (patches / '0051-low-spec-phase18-n100-lock60.patch').read_text())
        apply('phase18b.patch', (patches / '0052-low-spec-phase18b-effects.patch').read_text())
        apply('upscale-pass-scratch.patch', (patches / '0071-reuse-upscale-pass-scratch.patch').read_text())
        apply('debug-targets.patch', (patches / '0072-skip-unused-debug-target-tracking.patch').read_text())
        apply('program-scan.patch', (patches / '0073-remember-scanned-program-binding.patch').read_text())
        apply('upload-rollback.patch', (patches / '0074-reclaim-unsubmitted-texture-staging.patch').read_text())
        apply('sampled-views.patch', (patches / '0075-inline-sampled-texture-views.patch').read_text())
        apply('retired-target-views.patch', (patches / '0076-retire-render-target-views-contiguously.patch').read_text())
        apply('program-texture-snapshots.patch', (patches / '0077-share-identical-program-texture-snapshots.patch').read_text())
        apply('program-prebuild-keys.patch', (patches / '0078-share-program-prebuild-keys.patch').read_text())
        apply('program-texture-blocks.patch', (patches / '0079-block-program-texture-snapshots.patch').read_text())
        apply('deferred-textures.patch', (patches / '0080-store-deferred-texture-keys-contiguously.patch').read_text())
        apply('pipeline-vertex-slices.patch', (patches / '0081-pack-pipeline-prebuild-vertex-inputs.patch').read_text())
        apply('repeat-pipeline-prebuild.patch', (patches / '0082-skip-repeat-pipeline-prebuild-lookups.patch').read_text())
        apply('gate-renderer-diagnostics.patch', (patches / '0083-gate-renderer-log-only-work.patch').read_text())
        apply('large-texture-hash.patch', (patches / '0084-skip-unused-large-texture-hashes.patch').read_text())
        apply('pending-pipeline-results.patch', (patches / '0085-write-pipeline-results-into-pending-nodes.patch').read_text())
        apply('native-cpu-profile.patch', (patches / '0086-opt-in-native-cpu-profile.patch').read_text())
        apply('native-sampler-lod.patch', (patches / '0087-quantize-native-sampler-lod-once.patch').read_text())
        apply('native-draw-scissor.patch', (patches / '0088-skip-rounding-at-native-scissor-scale.patch').read_text())
        apply('native-texture-cadence.patch', (patches / '0089-guard-native-texture-cadence-work.patch').read_text())
        apply('serial-snapshot-batches.patch', (patches / '0090-skip-sizing-serial-snapshot-batches.patch').read_text())
        apply('native-submit-profiling.patch', (patches / '0091-gate-native-submit-profiling.patch').read_text())
        apply('native-prebuilt-program-nodes.patch', (patches / '0092-transfer-prebuilt-program-nodes.patch').read_text())
        apply('native-program-bindings.patch', (patches / '0093-reserve-native-program-descriptors.patch').read_text())
        apply('native-sampler-material.patch', (patches / '0094-skip-unused-sampler-material-lookups.patch').read_text())
        apply('native-shader-stage-ranges.patch', (patches / '0095-inline-native-shader-code-ranges.patch').read_text())
        apply('native-prefetch-discovery.patch', (patches / '0096-skip-disabled-texture-prefetch-discovery.patch').read_text())
        apply('native-graphics-diagnostic-keys.patch', (patches / '0097-skip-disabled-renderer-diagnostic-key-sets.patch').read_text())
        apply('native-pipeline-cache-retry.patch', (patches / '0098-retry-busy-native-pipeline-cache-save.patch').read_text())
        apply('native-pipeline-cache-close.patch', (patches / '0099-preserve-pipeline-cache-on-write-failure.patch').read_text())
        apply('native-upscale-pass-classification.patch', (patches / '0100-coalesce-upscale-pass-classification.patch').read_text())
        apply('native-early-ui-targets.patch', (patches / '0101-inline-early-ui-target-references.patch').read_text())
        apply('native-precompile-memory.patch', (patches / '0102-release-precompile-stage-memory.patch').read_text())
        apply('native-texture-handle-cbuf.patch', (patches / '0103-avoid-rewriting-texture-handle-cbuf.patch').read_text())
        apply('native-swizzle-format.patch', (patches / '0105-avoid-layout-calculation-for-native-swizzle.patch').read_text())
        apply('native-vertex-input-mask.patch', (patches / '0106-precompute-vertex-input-read-mask.patch').read_text())
        source = (root / RENDERER).read_text()
        vertex_mask_begin = source.index('u32 VertexInputMask(')
        vertex_mask_end = source.index('struct ProgramEntry {', vertex_mask_begin)
        vertex_mask_source = source[vertex_mask_begin:vertex_mask_end]
        layout_begin = source.index('    static constexpr u32 kZeroStream', vertex_mask_end)
        layout_end = source.index('    // Layouts depend only', layout_begin)
        layout = source[layout_begin:layout_end]
        (root / 'native_vertex_input_mask.inc').write_text(vertex_mask_source + layout)
        loop = ('        for (u32 inputs = vs.vertex_inputs; inputs; inputs &= inputs - 1) {\n'
                '            const u32 i = static_cast<u32>(std::countr_zero(inputs));')
        assert layout.count(loop) == 1
        (root / 'native_vertex_input_reference.inc').write_text(
            layout[layout.index('    static void ComputeVertexLayoutInto'):].replace(
                'ComputeVertexLayoutInto', 'ReferenceLayout').replace(
                loop, '        for (u32 i = 0; i < 32; ++i) {\n'
                      '            if (!vs.info.loads.Generic(i)) continue;'))
        assert 'entry.stages.back().vertex_inputs = VertexInputMask(t.info.loads);' in source
        assert 'entry.vertex_inputs != vs.vertex_inputs' in source
        vertex_exe = root / 'native_vertex_input_mask_test'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-I', str(root), str(ROOT / 'tests/native_vertex_input_mask_fixture.cpp'),
                        '-o', str(vertex_exe)], check=True)
        subprocess.run([str(vertex_exe)], check=True)
        apply('native-storage-uniform-write.patch', (patches / '0107-precompute-storage-uniform-write.patch').read_text())
        storage_source = (root / RENDERER).read_text()
        types_begin = storage_source.index('constexpr u32 kNoFallbackUniformWrite')
        types_end = storage_source.index('\n};', types_begin) + len('\n};')
        append_begin = storage_source.index('    static void AppendProgramBindings(')
        append_end = storage_source.index('\n    }', append_begin) + len('\n    }')
        read_begin = storage_source.index('                    const u64 uniform_offset = writes[d.fallback_uniform_write]')
        read_end = storage_source.index('\n                }', read_begin)
        (root / 'native_storage_uniform_types.inc').write_text(storage_source[types_begin:types_end] + '\n')
        (root / 'native_storage_uniform_append.inc').write_text(storage_source[append_begin:append_end] + '\n')
        (root / 'native_storage_uniform_read.inc').write_text(
            'if (d.fallback_uniform_write != kNoFallbackUniformWrite) {\n' +
            storage_source[read_begin:read_end] + '\n}\n')
        assert 'w.dstBinding = static_cast<u32>(writes.size());' in storage_source
        assert 'draw_cbuf_ring' not in storage_source
        storage_exe = root / 'native_storage_uniform_write_test'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-I', str(root), str(ROOT / 'tests/native_storage_uniform_write_fixture.cpp'),
                        '-o', str(storage_exe)], check=True)
        subprocess.run([str(storage_exe)], check=True)
        apply('native-sampled-view-key.patch', (patches / '0108-key-native-sampled-views-by-exact-range.patch').read_text())
        view_source = (root / RENDERER).read_text()
        sample_fn = view_source.index('    static std::tuple<VkFormat, u32, u64> SampleViewKey(')
        sample_end = view_source.index('    static VkImageSubresourceRange Range(', sample_fn)
        view_map = next(line for line in view_source.splitlines() if '> sample_views;' in line)
        alloc = view_source.index('        vk.vkBindImageMemory(device, img.image, img.memory, 0);')
        alloc = view_source.index('        VkImageViewCreateInfo vci{', alloc)
        alloc_end = view_source.index('\n    }', alloc)
        view_fixture = (ROOT / 'tests/native_sampled_view_key_fixture.cpp').read_text()
        view_test = root / 'native_sampled_view_key_test.cpp'
        view_test.write_text(view_fixture.replace('/* EXACT_SAMPLED_VIEW_MAP */', view_map)
                             .replace('/* EXACT_SAMPLE_FUNCTIONS */', view_source[sample_fn:sample_end])
                             .replace('/* EXACT_ALLOCATION_TAIL */', view_source[alloc:alloc_end]))
        view_exe = root / 'native_sampled_view_key_test'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(view_test), '-o', str(view_exe)], check=True)
        subprocess.run([str(view_exe)], check=True)
        apply('skip-empty-predecode-cache.patch',
              (patches / '0110-skip-empty-predecode-cache-lookups.patch').read_text())
        predecode_source = (root / RENDERER).read_text()
        def predecode_region(src, start, stop):
            begin = src.index(start, src.index('    void PrefetchTextures('))
            return src[begin:src.index(stop, begin)]
        markers = ('    SampledTexture UploadTextureInner(', '    // ---')
        batch_end = '            const auto t1 = std::chrono::steady_clock::now();'
        base_upload = predecode_region(view_source, *markers).replace(
            'UploadTextureInner', 'UploadTextureReference')
        new_upload = predecode_region(predecode_source, *markers)
        # The enabled branch retains the exact cache calls and decode order.
        base_batch = predecode_region(view_source, '            size_t missing = 0;', batch_end)
        new_batch = predecode_region(predecode_source, '            // With no background workers', batch_end)
        cache_fixture = (ROOT / 'tests/native_predecode_fastpath_fixture.cpp').read_text()
        cache_test = root / 'native_predecode_fastpath_test.cpp'
        cache_test.write_text(cache_fixture.replace('/* EXACT_UPLOAD_BOTH */', base_upload + new_upload)
                              .replace('/* EXACT_BATCH_BOTH */',
                                       'if constexpr (candidate) {\n' + new_batch + '} else {\n' + base_batch + '}'))
        cache_exe = root / 'native_predecode_fastpath_test'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-pthread', str(cache_test), '-o', str(cache_exe)], check=True)
        subprocess.run([str(cache_exe)], check=True)
        apply('native-memory-types.patch', (patches / '0111-index-vulkan-memory-types.patch').read_text())
        memory_source = (root / RENDERER).read_text()
        memory_start = memory_source.index('    enum class MemoryUse')
        memory_end = memory_source.index('    bool CreateUploadRing()', memory_start)
        old_memory_start = predecode_source.index('    std::optional<u32> FindMemory(')
        old_memory_end = predecode_source.index('    bool CreateUploadRing()', old_memory_start)
        fixture = (ROOT / 'tests/vulkan_memory_type_fixture.cpp').read_text()
        memory_test = root / 'vulkan_memory_type_test.cpp'
        memory_test.write_text(fixture.replace('/* EXACT_MASK_LOOKUP */', memory_source[memory_start:memory_end])
                               .replace('/* EXACT_LINEAR_LOOKUP */', predecode_source[old_memory_start:old_memory_end]))
        assert memory_source.index('SetMemoryTypeMasks(memory_props);') < memory_source.index('!CreateUploadRing()')
        memory_exe = root / 'vulkan_memory_type_test'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(memory_test), '-o', str(memory_exe)], check=True)
        subprocess.run([str(memory_exe)], check=True)
        apply('native-layer-copy-offsets.patch', (patches / '0112-initialize-layer-copy-offsets.patch').read_text())
        apply('native-uint-output-mask.patch', (patches / '0113-cache-integer-output-mask-on-bind.patch').read_text())
        apply('native-render-pass-formats.patch', (patches / '0114-record-render-pass-formats-only-for-validation.patch').read_text())
        apply('native-exact-image-storage-search.patch', (patches / '0115-reuse-exact-image-search-for-storage-fallback.patch').read_text())
        apply('native-allocated-descriptor-cache-key.patch', (patches / '0116-batch-allocated-descriptor-cache-key-writes.patch').read_text())
        apply('native-borrow-snapshot-jobs.patch', (patches / '0117-borrow-already-partitioned-snapshot-jobs.patch').read_text())
        apply('native-prefetch-key-membership.patch', (patches / '0118-use-inline-and-dense-texture-prefetch-membership.patch').read_text())
        apply('native-init-live-image-barriers.patch', (patches / '0119-initialize-only-live-image-barriers.patch').read_text())
        apply('native-reserve-buffer-records.patch', (patches / '0120-reserve-only-buffer-descriptor-records.patch').read_text())
        apply('native-prefetch-live-records.patch',
              (patches / '0121-construct-prefetched-textures-only-when-ready.patch').read_text())
        apply('native-log-texture-deferrals.patch',
              (patches / '0122-log-prefetch-deferrals-and-skipped-draws.patch').read_text())
        apply('native-prebuild-shader-stage-views.patch', (patches / '0123-borrow-prebuild-shader-stage-views.patch').read_text())
        apply('native-program-lookup-key.patch', (patches / '0124-skip-ordinary-program-key-copies.patch').read_text())
        apply('native-pipeline-attachment-arena.patch',
              (patches / '0125-store-queued-pipeline-attachments-in-arenas.patch').read_text())
        apply('native-zero-texture-sampling.patch',
              (patches / '0126-skip-redundant-zero-texture-hashing.patch').read_text())
        apply('native-inline-texture-prefetch-list.patch',
              (patches / '0127-keep-short-texture-prefetch-lists-inline.patch').read_text())
        apply('native-texture-batch-boundary-cost.patch',
              (patches / '0128-reuse-texture-batch-boundary-estimates.patch').read_text())
        apply('native-pipeline-walk-state.patch',
              (patches / '0129-copy-only-pipeline-walk-state.patch').read_text())
        apply('native-program-memo-key.patch',
              (patches / '0130-borrow-cached-program-stage-keys.patch').read_text())
        apply('native-pass-first-color.patch',
              (patches / '0131-retain-only-first-color-target-for-pass-diagnostics.patch').read_text())
        apply('native-texture-decode-return-slot.patch',
              (patches / '0132-decode-linear-textures-into-the-return-object.patch').read_text())
        uint_source = (root / RENDERER).read_text()
        assert 'texture_prefetch_deferred_bursts,texture_deferred_skipped_draws' in uint_source
        assert 'textures_deferred_frames, skip_deferred);' in uint_source
        # Reuse the mixed-descriptor fixture with the final layout builder and
        # exact draw-side reserve. The older fixture above still tests patch 0107.
        append_begin = uint_source.index('    static void AppendProgramBindings(')
        append_end = uint_source.index('\n    }', append_begin) + len('\n    }')
        (root / 'native_storage_uniform_append.inc').write_text(uint_source[append_begin:append_end] + '\n')
        field = next(line.strip() for line in uint_source.splitlines() if 'u32 draw_buffer_infos = 0;' in line)
        reserve = next(line.strip() for line in uint_source.splitlines() if 'buffer_infos.reserve(prog->draw_buffer_infos)' in line)
        (root / 'native_buffer_info_count.inc').write_text(field + '\n')
        (root / 'native_buffer_info_reserve.inc').write_text(reserve + '\n')
        assert uint_source.count('buffer_infos.push_back({ring, *off,') == 2
        buffer_exe = root / 'native_buffer_info_reserve_test'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-DBUFFER_INFO_RESERVE', '-I', str(root),
                        str(ROOT / 'tests/native_storage_uniform_write_fixture.cpp'),
                        '-o', str(buffer_exe)], check=True)
        subprocess.run([str(buffer_exe)], check=True)
        uint_begin = uint_source.index('    static u32 UintOutputMask(')
        uint_end = uint_source.index('    ProgramEntry* GetProgram(', uint_begin)
        binding = '        st.uint_output_mask = UintOutputMask(st);'
        assert uint_source.count('st.uint_output_mask = UintOutputMask(st);') == 2
        targets_begin = uint_source.index('    void ApplyRenderTargets(')
        assert uint_source.rindex('st.color_formats.push_back(view_format);', targets_begin) < uint_source.index(binding, targets_begin)
        assert 'const u32 uint_mask = st.uint_output_mask;' in uint_source
        assert 'ProgramLookupKey(program_key, st.program, st.uint_output_mask)' in uint_source
        assert 'const auto [it, inserted] = programs.try_emplace(datas);' in uint_source
        key_begin = uint_source.index('    static const std::vector<u64>& ProgramLookupKey(')
        (root / 'native_program_lookup_key.inc').write_text(uint_source[key_begin:uint_begin])
        key_exe = root / 'program_lookup_key'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-I', str(root), str(ROOT / 'tests/native_program_lookup_key_fixture.cpp'),
                        '-o', str(key_exe)], check=True)
        subprocess.run([str(key_exe)], check=True)
        memo_begin = uint_source.index('    ProgramEntry* GetProgram(')
        memo_end = uint_source.index('    /// A speculative program', memo_begin)
        assert uint_source.count('last_program = nullptr;\n') == 3
        assert uint_source.count('last_program_stages = {};') == 3
        memo_fixture = (ROOT / 'tests/native_program_memo_fixture.cpp').read_text()
        memo_test = root / 'native_program_memo.cpp'
        memo_test.write_text(memo_fixture.replace('/* EXACT_KEY */', uint_source[key_begin:uint_begin])
                                         .replace('/* EXACT_MEMO */', uint_source[memo_begin:memo_end]))
        memo_exe = root / 'native_program_memo'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(memo_test), '-o', str(memo_exe)], check=True)
        for memo in ('0', '1'):
            subprocess.run([str(memo_exe)], env=dict(os.environ, KARTRECOMP_PROGRAM_MEMO=memo), check=True)
        uint_fixture = (ROOT / 'tests/uint_output_mask_fixture.cpp').read_text()
        uint_test = root / 'uint_output_mask_test.cpp'
        uint_test.write_text(uint_fixture.replace('/* EXACT_MASK */', 'using PipelineWalkState = DrawState;\n' + uint_source[uint_begin:uint_end])
                             .replace('/* EXACT_BIND */', binding))
        uint_exe = root / 'uint_output_mask_test'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(uint_test), '-o', str(uint_exe)], check=True)
        subprocess.run([str(uint_exe)], check=True)
        swizzle_begin = source.index("                    // The texture's own channel swizzle")
        swizzle_end = source.index('                    const VkImageView view = SampleViewFor(', swizzle_begin)
        swizzle = source[swizzle_begin:swizzle_end]
        assert 'FixSwizzle(VideoCommon::PixelFormatFromTIC(tic),' in swizzle
        assert 'VideoCommon::ImageInfo' not in swizzle
        texture_base = source.index('constexpr u32 kTextureHandleBase')
        texture_cbuf = source.index('void WriteTextureHandleCbuf(', texture_base)
        texture_end = source.index('/// Shader stage -> NVN stage index', texture_cbuf)
        (root / 'native_texture_handle_cbuf.inc').write_text(
            source[texture_base:source.index('\n', texture_base)+1] + source[texture_cbuf:texture_end])
        assert source.count('WriteTextureHandleCbuf(') == 2
        cbuf_exe = root / 'native_texture_handle_cbuf_test'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-I', str(root), str(ROOT / 'tests/native_texture_handle_cbuf_fixture.cpp'),
                        '-o', str(cbuf_exe)], check=True)
        subprocess.run([str(cbuf_exe)], check=True)
        precompile_begin = source.index('    int Precompile(')
        precompile_end = source.index('    ~VulkanShadowBackend()', precompile_begin)
        precompile = source[precompile_begin:precompile_end]
        index_begin = precompile.index('        std::vector<const decltype(by_file)::value_type*> files;')
        index_end = precompile.index('        std::mutex code_mutex;', index_begin)
        index_read = precompile.index('            const auto& [file, refs] = *files[i];', index_end)
        index_free = precompile.index('        decltype(files){}.swap(files);', index_read)
        walk_end = precompile.index('        by_file.clear();', index_free) + len('        by_file.clear();\n')
        (root / 'native_precompile_index.inc').write_text(precompile[index_begin:index_end])
        (root / 'native_precompile_walk.inc').write_text(
            precompile[index_read:precompile.index('\n', index_read)+1])
        (root / 'native_precompile_release.inc').write_text(precompile[index_free:walk_end])
        assert precompile.index('run_workers(file_count,') < index_read < index_free
        assert (precompile.index('run_workers(builds.size(),') < precompile.index('decltype(codes){}.swap(codes);')
                < precompile.index('run_workers(pipes.size(),'))
        assert 'listed.size(), file_count, files_missing.load()' in precompile
        precompile_exe = root / 'native_precompile_memory_test'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O1', '-g', '-Wall', '-Wextra',
                        '-Werror', '-pthread', '-I', str(root), '-I', str((root / HEADER).parent),
                        str(ROOT / 'tests/native_precompile_memory_fixture.cpp'), '-o', str(precompile_exe)], check=True)
        subprocess.run([str(precompile_exe)], check=True)
        diagnostics_begin = source.index('    static bool FirstGraphicsDiagnostic(')
        diagnostics_end = source.index('    /// Bump allocation', diagnostics_begin)
        (root / 'native_graphics_diagnostic_keys.inc').write_text(source[diagnostics_begin:diagnostics_end])
        diagnostics_exe = root / 'native_graphics_diagnostic_keys_test'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-I', str(root),
                        str(ROOT / 'tests/native_graphics_diagnostic_keys_fixture.cpp'), '-o', str(diagnostics_exe)], check=True)
        env = os.environ.copy()
        env.pop('FIXTURE_LOG', None)
        subprocess.run([str(diagnostics_exe)], env=env, check=True)
        subprocess.run([str(diagnostics_exe)], env=dict(env, FIXTURE_LOG='1'), check=True)
        assert source.count('FirstGraphicsDiagnostic(') == 6
        ranges_begin = source.index('    using StageCodeRange = ')
        ranges_end = source.index('    static size_t ProgramBindingCount(', ranges_begin)
        (root / 'native_stage_ranges.inc').write_text(source[ranges_begin:ranges_end])
        ranges_exe = root / 'native_stage_ranges_test'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-I', str(root),
                        str(ROOT / 'tests/native_stage_ranges_fixture.cpp'), '-o', str(ranges_exe)], check=True)
        subprocess.run([str(ranges_exe)], check=True)
        bindings_begin = source.index('    static size_t ProgramBindingCount(')
        bindings_end = source.index('    /// Translates one NVN program', bindings_begin)
        (root / 'native_program_bindings.inc').write_text(source[bindings_begin:bindings_end])
        bindings_exe = root / 'native_program_bindings_test'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-I', str(root),
                        str(ROOT / 'tests/native_program_bindings_fixture.cpp'), '-o', str(bindings_exe)], check=True)
        subprocess.run([str(bindings_exe)], check=True)
        bitmap_start = source.index('    class TextureIdSet {')
        bitmap_stop = source.index('    /// Translates the frame', bitmap_start)
        (root / 'native_prefetch_bitmap.inc').write_text(source[bitmap_start:bitmap_stop])
        programs_begin = source.index('    void PrebuildPrograms(')
        programs_end = source.index('    /// Compiles the frame', programs_begin)
        (root / 'native_prebuilt_program_nodes.inc').write_text(source[programs_begin:programs_end])
        programs_exe = root / 'native_prebuilt_program_nodes_test'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-pthread', '-I', str(root),
                        str(ROOT / 'tests/native_prebuilt_program_nodes_fixture.cpp'), '-o', str(programs_exe)], check=True)
        program_env = os.environ.copy()
        program_env.pop('KARTRECOMP_NATIVE_NOPARALLEL', None)
        program_env.pop('KARTRECOMP_NATIVE_NOPREFETCH', None)
        for args in (('1', '0', '1'), ('1', '1', '1'), ('1', '32', '1'), ('1', '513', '4')):
            subprocess.run([str(programs_exe), *args], env=program_env, check=True)
        subprocess.run([str(programs_exe)], env=dict(program_env, KARTRECOMP_NATIVE_NOPARALLEL='1'), check=True)
        subprocess.run([str(programs_exe)], env=dict(program_env, KARTRECOMP_NATIVE_NOPREFETCH='1'), check=True)
        cadence_start = source.index('    static bool TextureCheckDue(')
        cadence_end = source.index('    /// View of a guest texture', cadence_start)
        (root / 'native_texture_cadence.inc').write_text(source[cadence_start:cadence_end])
        cadence_exe = root / 'native_texture_cadence_test'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-I', str(root),
                        str(ROOT / 'tests/native_texture_cadence_fixture.cpp'), '-o', str(cadence_exe)], check=True)
        for backoff in ('0', '1'):
            subprocess.run([str(cadence_exe)], env=dict(os.environ, KARTRECOMP_TEXCHECK_BACKOFF=backoff), check=True)
        scissor_start = source.index('    static u32 ScaleDim(')
        scissor_end = source.index('    /// Ultra quality: shadow maps', scissor_start)
        (root / 'native_draw_scissor.inc').write_text(source[scissor_start:scissor_end])
        scissor_exe = root / 'native_draw_scissor_test'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-I', str(root),
                        str(ROOT / 'tests/native_draw_scissor_fixture.cpp'), '-o', str(scissor_exe)], check=True)
        subprocess.run([str(scissor_exe)], check=True)
        lod_start = source.index('    int SceneLodQuarterSteps() const {')
        lod_end = source.index('    /// Whether a guest texture', lod_start)
        (root / 'native_sampler_lod.inc').write_text(source[lod_start:lod_end])
        lod_exe = root / 'native_sampler_lod_test'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-I', str(root),
                        str(ROOT / 'tests/native_sampler_lod_fixture.cpp'), '-o', str(lod_exe)], check=True)
        for value in ('0', '1'):
            subprocess.run([str(lod_exe)], env=dict(os.environ, KARTRECOMP_LOD_RES=value), check=True)
        profile_start = source.index('struct Profile {')
        profile_end = source.index('\n};', profile_start) + len('\n};')
        (root / 'native_cpu_profile.inc').write_text(source[profile_start:profile_end])
        profile_exe = root / 'native_cpu_profile_test'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-pthread', '-I', str(root),
                        str(ROOT / 'tests/native_cpu_profile_fixture.cpp'), '-o', str(profile_exe)], check=True)
        for value, expected in ((None, 'off'), ('0', 'off'), ('10', 'off'), ('1', 'on')):
            env = os.environ.copy()
            env.pop('KARTRECOMP_NATIVE_CPU_PROFILE', None)
            if value is not None:
                env['KARTRECOMP_NATIVE_CPU_PROFILE'] = value
            subprocess.run([str(profile_exe), expected], env=env, check=True)
        for cxx in ('g++', 'clang++'):
            exe = root / ('effects-' + cxx)
            subprocess.run([cxx, '-std=c++20', '-Wall', '-Wextra', '-Werror', '-I', str(root / 'src'),
                            str(ROOT / 'tests/test_low_spec_effects.cpp'), '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True)
        print('Phase 18B bloom extent policy PASS (GCC and Clang)')
        # Compile the actual patched member declaration from a const owner,
        # matching BuildProgram's qualifier instead of testing only a bare cache.
        cache_members = [line.strip() for line in (root / RENDERER).read_text().splitlines()
                         if 'ShaderModuleReuse<VkShaderModule, u32> shader_module_reuse;' in line]
        assert len(cache_members) == 1
        shader_fixture = (ROOT / 'tests/shader_module_reuse_fixture.cpp').read_text()
        assert shader_fixture.count('/* EXACT_CACHE_MEMBER */') == 1
        shader_test = root / 'shader_module_reuse_fixture.cpp'
        shader_test.write_text(shader_fixture.replace('/* EXACT_CACHE_MEMBER */', cache_members[0]))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-pthread', '-I', str(root),
                        str(shader_test),
                        '-o', str(root / 'shader_module_reuse_test')], check=True)
        subprocess.run([str(root / 'shader_module_reuse_test')], check=True, timeout=120)
        # Build the exact budget policy from the integration patch (not a copy).
        graphics = 'src/core/arm/recomp/graphics/GraphicsBudget.h'
        bridge = (patches / '0049-native-device-context.patch').read_text()
        bridge_path = 'src/core/arm/recomp/graphics/DeviceContextBridge.cpp'
        apply('device-context-bridge.patch', section(bridge, bridge_path))
        rt_source = (root / bridge_path).read_text()
        rt_bridge = rt_source[rt_source.rindex('namespace Core::NativeGameFns {'):]
        assert 'base + RT::SizingEntry' in rt_bridge
        assert 'base + RT::StrideSite' not in rt_bridge
        assert 'RT::MatchesSignatures(read)' in rt_bridge
        assert rt_bridge.count('mem.Write32(desc + 8,') == 1
        assert 'Write16(' not in rt_bridge
        (root / 'rt_bridge.inc').write_text(rt_bridge)
        apply('graphics-budget.patch', section(bridge, graphics))
        apply('render-target-budget.patch', section(bridge, 'src/core/arm/recomp/graphics/RenderTargetBudget.h'))
        for cxx in ('g++', 'clang++'):
            exe = root / ('graphics-budget-' + cxx)
            subprocess.run([cxx, '-std=c++20', '-O2', '-Wall', '-Wextra', '-Werror',
                            '-I', str(root / 'src'), str(ROOT / 'tests/test_graphics_budget.cpp'),
                            '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True)
        exe = root / 'graphics-budget-sanitized'
        subprocess.run(['clang++', '-std=c++20', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                        '-fsanitize=address,undefined', '-I', str(root / 'src'),
                        str(ROOT / 'tests/test_graphics_budget.cpp'), '-o', str(exe)], check=True)
        subprocess.run([str(exe)], check=True)
        for cxx, flags in (('g++', []), ('clang++', []), ('clang++', ['-fsanitize=address,undefined'])):
            exe = root / 'rt-budget-test'
            subprocess.run([cxx, '-std=c++20', '-Wall', '-Wextra', '-Werror', *flags,
                            '-I', str(root / 'src'), str(ROOT / 'tests/test_render_target_budget.cpp'),
                            '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True)
        for cxx, flags in (('g++', []), ('clang++', []), ('clang++', ['-fsanitize=address,undefined'])):
            exe = root / 'rt-bridge-test'
            subprocess.run([cxx, '-std=c++20', '-Wall', '-Wextra', '-Werror', *flags,
                            '-I', str(root / 'src'), '-I', str(root),
                            str(ROOT / 'tests/rt_bridge_fixture.cpp'), '-o', str(exe)], check=True)
            for mode in ('720', '540', 'off', 'bad', 'default'):
                env = dict(os.environ, KARTRECOMP_LOW_SPEC='1', KARTRECOMP_NATIVE_DEVICE_CONTEXT='1',
                           KARTRECOMP_LOW_SPEC_RT='720' if mode == 'bad' else mode)
                for key in ('KARTRECOMP_LOW_SPEC_RT_TRACE', 'KARTRECOMP_NATIVE_KEEP_NVN'):
                    env.pop(key, None)
                if mode == 'default':
                    env.pop('KARTRECOMP_LOW_SPEC_RT')
                subprocess.run([str(exe), mode], env=env, check=True)
        print('Graphics and RT budget/ABI6 bridge PASS (GCC, Clang, ASan/UBSan; mocked memory/NVN)')
        hook = 'src/core/nvn_host/nvn_host.cpp'
        apply('nvn-hook-base.patch', section(second, hook))
        apply('clear-aspects.patch', (patches / '0048-low-spec-clear-aspects.patch').read_text())
        apply('internal-rt.patch', (patches / '0050-low-spec-internal-render-targets.patch').read_text())
        assert 'c.index = Arg32(ctx, 3); // ClearDepthStencil' in (root / hook).read_text()
        clear_test = root / 'clear_aspects.cpp'
        clear_test.write_text('''#include "src/suyu_cmd/native_gpu/low_spec_clear_aspects.h"
#include <cassert>
int main(){
    using KartRecomp::LowSpec::SelectClearAspects;
    for(unsigned aspects=0;aspects<4;++aspects)
        for(unsigned depth=0;depth<3;++depth)
            for(unsigned mask=0;mask<256;++mask){
                bool d=aspects&1,s=aspects&2;
                auto p=SelectClearAspects(d,s,depth,mask);
                bool supported=depth<=1&&(!s||mask==0||mask==255);
                assert(p.supported==supported);
                if(supported){
                    assert(p.depth==(d&&depth!=0));
                    assert(p.stencil==(s&&mask!=0));
                }
            }
}
''')
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-I', str(root), str(clear_test), '-o', str(root / 'clear_aspects_test')], check=True)
        subprocess.run([str(root / 'clear_aspects_test')], check=True)
        source = (root / RENDERER).read_text()
        debug_start = source.index('    static bool DebugTargetGrid()')
        debug_end = source.index('    void TraceDummyTexture(', debug_start)
        debug_fixture = (ROOT / 'tests/debug_draw_targets_fixture.cpp').read_text()
        debug_test = root / 'debug_draw_targets.cpp'
        debug_test.write_text(debug_fixture.replace('/* EXACT_DEBUG_TARGETS */', source[debug_start:debug_end]))
        debug_exe = root / 'debug_draw_targets'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(debug_test), '-o', str(debug_exe)], check=True)
        debug_env = dict(os.environ)
        debug_env.pop('KARTRECOMP_NATIVE_VIEW', None)
        subprocess.run([str(debug_exe)], env=debug_env, check=True)
        for view in ('grid', 'not-grid'):
            subprocess.run([str(debug_exe)], env=dict(debug_env, KARTRECOMP_NATIVE_VIEW=view), check=True)
        diag_begin = source.index('    void TraceDummyTexture(')
        diag_end = source.index('    /// Texture for one sampler', diag_begin)
        diag_fixture = (ROOT / 'tests/renderer_diagnostics_fixture.cpp').read_text()
        diag_test = root / 'renderer_diagnostics.cpp'
        diag_test.write_text(diag_fixture.replace('/* EXACT_DIAGNOSTICS */', source[diag_begin:diag_end]))
        diag_exe = root / 'renderer_diagnostics'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(diag_test), '-o', str(diag_exe)], check=True)
        for log in (False, True):
            for trace in (False, True):
                diag_env = dict(os.environ)
                for opt, enabled in (('NVN_RE', log), ('FACE_TRACE', trace)):
                    k = f'KARTRECOMP_{opt}'
                    diag_env.pop(k, None)
                    if enabled:
                        diag_env[k] = '1'
                subprocess.run([str(diag_exe)], env=diag_env, check=True)
        assert 'if (log_draw_summary) RecordFrameDrawSummary(st, done);' in source
        assert source.count('if (log_draw_summary)') == 2
        assert source.count('        BeginDebugTargetTracking();') == 1
        assert source.count('        RecordDebugDrawTargets(st.colors);') == 1
        upscale_begin = source.index('    struct UpscalePass {')
        upscale_end = source.index('    void BeginFrameScale', upscale_begin)
        upscale_fixture = (ROOT / 'tests/upscale_pass_fixture.cpp').read_text()
        upscale_test = root / 'upscale_pass.cpp'
        upscale_test.write_text(upscale_fixture.replace('/* EXACT_UPSCALE */', source[upscale_begin:upscale_end]))
        upscale_exe = root / 'upscale_pass'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(upscale_test), '-o', str(upscale_exe)], check=True)
        upscale_env = dict(os.environ)
        for key in ('KARTRECOMP_PASS_LOG', 'KARTRECOMP_PASS_LOG_FROM'):
            upscale_env.pop(key, None)
        subprocess.run([str(upscale_exe)], env=upscale_env, check=True)
        subprocess.run([str(upscale_exe)], env=dict(upscale_env, KARTRECOMP_PASS_LOG='1'), check=True)
        assert source.count('shader_module_reuse.Acquire(') == 1
        assert source.count('shader_module_reuse.Release(') == 2
        begin_present = source.index('    static bool FullPresentWrite(')
        end_present = source.index('    void PresentBody(', begin_present)
        present_test = root / 'present_write.cpp'
        present_test.write_text((ROOT / 'tests/present_write_fixture.cpp').read_text().replace(
            '/* EXACT_GUARD */', source[begin_present:end_present]))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(present_test), '-o', str(root / 'present_write_test')], check=True)
        subprocess.run([str(root / 'present_write_test')], check=True, timeout=120)
        present_body = source[end_present:source.index('    bool InitFrameGen()', end_present)]
        assert present_body.count('vk.vkCmdClearColorImage(') == 1
        assert 'if (!FullPresentWrite(' in present_body
        assert present_body.index('MemoryBarrier();') < present_body.index('vk.vkCmdBlitImage(')
        init_begin = source.index('    static bool BatchImageInitEnabled()')
        init_end = source.index('    static bool FirstGraphicsDiagnostic(', init_begin)
        init_fixture = (ROOT / 'tests/image_init_fixture.cpp').read_text().replace(
            '/* EXACT_IMAGE_INIT */', source[init_begin:init_end])
        init_test = root / 'image_init.cpp'
        init_test.write_text(init_fixture)
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(init_test), '-o', str(root / 'image_init_test')], check=True)
        for low, override in (('0', None), ('1', None), ('1', '0'), ('0', '1')):
            env_init = dict(os.environ, KARTRECOMP_LOW_SPEC=low)
            env_init.pop('KARTRECOMP_NATIVE_BATCH_IMAGE_INIT', None)
            if override is not None:
                env_init['KARTRECOMP_NATIVE_BATCH_IMAGE_INIT'] = override
            subprocess.run([str(root / 'image_init_test')], env=env_init, check=True, timeout=120)
        assert 'if (BatchImageInitEnabled()) FlushPendingImages();' in source
        descriptor_fixture = (ROOT / 'tests/descriptor_sync_fixture.cpp').read_text()
        for marker, start, end in (
            ('EXACT_BINDERS', '    void BindDrawDescriptorSet(', '    bool DrawImpl('),
            ('EXACT_WAIT', '    void WaitPrevFrame()', '    /// Hands the GPU'),
            ('EXACT_FSR', '    void FsrRun(', '    /// FSR 1 at the upscale point'),
        ):
            begin = source.index(start)
            finish = source.index(end, begin)
            descriptor_fixture = descriptor_fixture.replace('/* ' + marker + ' */', source[begin:finish])
        descriptor_test = root / 'descriptor_sync.cpp'
        descriptor_test.write_text(descriptor_fixture)
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(descriptor_test), '-o', str(root / 'descriptor_sync_test')], check=True)
        desc_options = dict(os.environ)
        for name in ('KARTRECOMP_NATIVE_PUSH_REUSE', 'KARTRECOMP_NATIVE_FSR_FLIGHT_SETS',
                     'KARTRECOMP_NATIVE_NO_BIND_REUSE', 'KARTRECOMP_LOW_SPEC'):
            desc_options.pop(name, None)
        for mode in ('baseline', 'reuse', 'force', 'low-spec', 'low-spec-explicit-off', 'low-spec-invalid'):
            env_desc = dict(desc_options)
            if mode in ('reuse', 'force'):
                env_desc.update(KARTRECOMP_NATIVE_PUSH_REUSE='1', KARTRECOMP_NATIVE_FSR_FLIGHT_SETS='1')
            if mode == 'force':
                env_desc['KARTRECOMP_NATIVE_NO_BIND_REUSE'] = '1'
            if mode.startswith('low-spec'):
                env_desc['KARTRECOMP_LOW_SPEC'] = '1'
            if mode == 'low-spec-explicit-off':
                env_desc['KARTRECOMP_NATIVE_FSR_FLIGHT_SETS'] = '0'
            if mode == 'low-spec-invalid':
                env_desc['KARTRECOMP_NATIVE_FSR_FLIGHT_SETS'] = 'invalid'
            subprocess.run([str(root / 'descriptor_sync_test')], env=env_desc, check=True, timeout=120)
        assert 'if (!fsr_barrier_done) MemoryBarrier();' in source
        print('Descriptor and synchronization tests PASS (six modes, low-spec EASU and FSR allocation fallback)')
        assert 'snapshot_uploads.Clear();' in source and 'shadow_uploads.Clear();' in source
        assert 'shadow_uploads.Invalidate(c.address);' in source and 'last_index_upload.Clear();' in source
        assert 'reuse && read_ok ? last_index_upload.Find' in source
        apply('readonly-upload-generation.patch',
              (patches / '0142-reset-per-frame-upload-caches-by-generation.patch').read_text())
        upload_test = root / 'readonly_upload_test'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-I', str(root), str(ROOT / 'tests/readonly_upload_fixture.cpp'),
                        '-o', str(upload_test)], check=True)
        subprocess.run([str(upload_test)], check=True, timeout=120)
        layout_begin = source.index('    static constexpr u32 kZeroStream')
        layout_end = source.index('    // ------------------------------------------------------------- programs', layout_begin)
        bitmap_begin = source.index('    class TextureIdSet {')
        bitmap_end = source.index('    // Small bursts stay on the stack', bitmap_begin)
        prefetch_key_end = source.index('    /// Translates the frame', bitmap_end)
        scan_begin = uint_source.index('    void PrebuildPrograms(')
        scan_end = uint_source.index('    /// Compiles the frame', scan_begin)
        comparator_begin = uint_source.index('    struct ProgramStagesLess {')
        comparator_end = uint_source.index('    using TextureTable =', comparator_begin)
        scan_fixture = (ROOT / 'tests/program_scan_fixture.cpp').read_text()
        scan_fixture = scan_fixture.replace('/* EXACT_STAGE_COMPARE */', uint_source[comparator_begin:comparator_end])
        scan_fixture = scan_fixture.replace('/* EXACT_ID_SET */', source[bitmap_begin:prefetch_key_end])
        scan_fixture = scan_fixture.replace('/* EXACT_PROGRAM_SCAN */', uint_source[scan_begin:scan_end])
        scan_test = root / 'program_scan.cpp'
        scan_test.write_text(scan_fixture)
        scan_exe = root / 'program_scan'
        dense_headers = os.environ.get('KARTRECOMP_UNORDERED_DENSE_INCLUDE')
        dense_flags = ['-I', dense_headers, '-DKARTRECOMP_USE_PINNED_DENSE'] if dense_headers else []
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-pthread',
                        '-Wall', '-Wextra', '-Werror', *dense_flags, str(scan_test), '-o', str(scan_exe)], check=True)
        for prefetch in (False, True):
            for parallel in (False, True):
                scan_env = dict(os.environ)
                for opt, enabled in (('NOPREFETCH', prefetch), ('NOPARALLEL', parallel)):
                    key = f'KARTRECOMP_NATIVE_{opt}'
                    if enabled:
                        scan_env.pop(key, None)
                    else:
                        scan_env[key] = '1'
                subprocess.run([str(scan_exe)], env=scan_env, check=True, timeout=120)
        print('Prebuild program scan: first draw, speculation and texture order PASS')
        settle_begin = source.index('    static u32 RemainingPrebuildFrames(')
        settle_end = source.index('    // Keep each worker', settle_begin)
        fixture = (ROOT / 'tests/layout_prebuild_fixture.cpp').read_text()
        fixture = fixture.replace('/* EXACT_VERTEX_MASK */', vertex_mask_source)
        fixture = fixture.replace('/* EXACT_LAYOUT */',
                                  'using PipelineWalkState = DrawState;\n' + source[layout_begin:layout_end])
        fixture = fixture.replace('/* EXACT_BITMAP */', source[bitmap_begin:bitmap_end])
        fixture = fixture.replace('/* EXACT_SETTLE */', source[settle_begin:settle_end])
        layout_test = root / 'layout_prebuild.cpp'
        layout_test.write_text(fixture)
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(layout_test), '-o', str(root / 'layout_prebuild_test')], check=True)
        for enabled in ('0', '1'):
            subprocess.run([str(root / 'layout_prebuild_test')],
                           env=dict(os.environ, KARTRECOMP_NATIVE_LAYOUT_CACHE=enabled), check=True, timeout=120)
        assert source.count('std::getenv("KARTRECOMP_NATIVE_TEX_BATCH_MIB")') == 1
        assert 'monotonic_ns,pid,texture_batch_mib,texture_batch_splits,texture_batch_oversized' in source
        assert 'monotonic_ns, pid, TextureBatchMiB(),' in source
        sample_begin = uint_source.index('    u64 SampleGuest(')
        sample_end = uint_source.index('    bool TakePredecoded(', sample_begin)
        (root / 'native_texture_sample.inc').write_text(uint_source[sample_begin:sample_end])
        sample_exe = root / 'native_texture_sample'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-I', str(root), str(ROOT / 'tests/native_texture_sample_fixture.cpp'),
                        '-o', str(sample_exe)], check=True)
        subprocess.run([str(sample_exe)], check=True)
        start_prefetch = uint_source.index('    static u32 TextureBatchMiB(')
        end_prefetch = uint_source.index('    /// Recorder:', start_prefetch)
        prefetch_test = root / 'prefetch_batch.cpp'
        list_begin = uint_source.index('    struct PrefetchTextureJob {')
        list_end = uint_source.index('    /// Translates the frame', list_begin)
        prefetch_test.write_text((ROOT / 'tests/prefetch_batch_fixture.cpp').read_text().replace(
            '/* EXACT_PREFETCH_LIST */', uint_source[list_begin:list_end]).replace(
            '/* PATCHED_PREFETCH */', uint_source[start_prefetch:end_prefetch]))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-pthread',
                        '-Wall', '-Wextra', '-Werror', '-I', str(root), str(prefetch_test),
                        '-o', str(root / 'prefetch_batch_test')], check=True)
        for batch in ('1', '4', '16'):
            env = dict(os.environ, KARTRECOMP_NATIVE_TEX_BATCH=batch, KARTRECOMP_NATIVE_TEX_BATCH_MIB='0',
                       KARTRECOMP_NATIVE_TEXTURE_WORKERS='2', KARTRECOMP_NATIVE_TEX_BUDGET_MS='0')
            subprocess.run([str(root / 'prefetch_batch_test')], env=env, check=True, timeout=120)
        for mem in ('0', '32'):
            env = dict(os.environ, KARTRECOMP_NATIVE_TEX_BATCH='4',
                       KARTRECOMP_NATIVE_TEX_BATCH_MIB=mem, KARTRECOMP_TEST_BATCH_RSS='1',
                       KARTRECOMP_NATIVE_TEXTURE_WORKERS='2', KARTRECOMP_NATIVE_TEX_BUDGET_MS='0')
            subprocess.run([str(root / 'prefetch_batch_test')], env=env, check=True, timeout=120)
        print('Prefetch batch metadata, payload order and memory target PASS')
        start = source.index('    static constexpr size_t MaxPipelineCacheBytes')
        end = source.index('    void LoadPipelineCache()', start)
        write_start = source.index('    void MaybeSavePipelineCache(')
        write_end = source.index('    void Shutdown()', write_start)
        cache_test = root / 'pipeline_cache_io.cpp'
        cache_test.write_text((ROOT / 'tests/pipeline_cache_io_fixture.cpp').read_text().replace(
            '/* PATCHED_CACHE_IO */', source[start:end] + source[write_start:write_end]))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-pthread', str(cache_test), '-o', str(root / 'pipeline_cache_io_test')], check=True)
        subprocess.run([str(root / 'pipeline_cache_io_test'), str(root / 'pipeline-cache')], check=True)
        assert source.count('upload_stream.SetBase(ring_ptr);') == 1
        assert source.count('KARTRECOMP_NATIVE_PIPELINE_WORKERS') == 2
        assert source.count('KARTRECOMP_NATIVE_TEXTURE_WORKERS') == 1
        assert source.count('KARTRECOMP_NATIVE_PRECOMPILE_WORKERS') == 1
        assert source.count('workers.reserve(n);') == 2
        # Compile the exact patched staging functions with a fault-injecting Vulkan mock.
        staging_begin = source.index('    std::optional<VkBuffer> CreateStaging(')
        staging_end = source.index('    SampledTexture UploadTexture(', staging_begin)
        staging_test = root / 'staging_test.cpp'
        staging_test.write_text((ROOT / 'tests/staging_lifetime_fixture.cpp').read_text().replace(
            '/* PATCHED_FUNCTIONS */', source[staging_begin:staging_end]))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(staging_test), '-o', str(root / 'staging_test')], check=True)
        subprocess.run([str(root / 'staging_test')], check=True)
        sanitizer = os.environ.get('KARTRECOMP_POOL_SANITIZER', '')
        if sanitizer not in ('', 'address,undefined', 'thread'):
            raise ValueError('unsupported pool sanitizer')
        pool_flags = ['-O2'] if not sanitizer else ['-O1', '-g', '-fno-omit-frame-pointer', '-fno-sanitize-recover=all', '-fsanitize=' + sanitizer, '-no-pie']
        begin = source.index('class StreamCopyPool {')
        end = source.index('\nclass SnapshotBuffer', begin)
        snap = root / 'snapshot_test.cpp'
        snap.write_text(r'''
#include <algorithm>
#include <atomic>
#include <condition_variable>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <system_error>
#include <span>
#include <thread>
#include <vector>
#include <cassert>
using u8=std::uint8_t; using u32=std::uint32_t; using u64=std::uint64_t;
namespace KrPlatform { void SetCurrentThreadName(const char*) {} }
namespace Core::NvnHost {
bool ReadGpuMemory(u64 gpu, u8* dst, u64 bytes) {
    if (gpu >> 63) return false;
    for (u64 i=0; i<bytes; ++i) dst[i]=static_cast<u8>((gpu+i)*31u);
    return true;
}
void ReadGpuMemoryInSubmit(u64 gpu,u8* dst,u64 bytes) {
    ReadGpuMemory(gpu,dst,bytes);
}
}
''' + source[begin:end] + r'''
int main() {
    {
        StreamCopyPool pool;
        constexpr size_t capacity = 512 * 1024;
        std::vector<u8> output(capacity + 32, 0x5a);
        pool.SetBase(output.data() + 16);
        for (unsigned round=0; round<200; ++round) {
            std::fill(output.begin(), output.end(), 0x5a);
            const unsigned count=1+round%7;
            const size_t bytes=round%2 ? 4096 : 65536;
            for (unsigned j=0;j<count;++j) {
                const u64 gpu=(j==2 ? 1ull<<63 : u64(round)*99991+j*101);
                pool.Push({gpu,j*bytes,bytes});
            }
            pool.Finish();
            pool.Finish();
            for (unsigned j=0;j<count;++j)
                for (size_t i=0;i<bytes;++i)
                    assert(output[16+j*bytes+i] == (j==2 ? 0 : static_cast<u8>((u64(round)*99991+j*101+i)*31u)));
            assert(pool.TakeFailures()==(count>2 ? 1u : 0u));
            assert(pool.TakeFailures()==0);
            for (size_t i=0;i<16;++i) assert(output[i]==0x5a);
            for (size_t i=16+count*bytes;i<output.size();++i) assert(output[i]==0x5a);
        }
    }
    for (bool zero_fill : {false,true}) {
        SnapshotCopyPool p(zero_fill);
        for (unsigned count=0;count<4;++count) {
            // Even three ranges exceeding the parallel byte threshold stay serial.
            constexpr size_t bytes=256*1024;
            std::vector<u8> out(bytes*count+2,0x5a);
            std::vector<SnapshotCopyPool::Job> jobs;
            for (unsigned j=0;j<count;++j)
                jobs.push_back({1000+j*101,j*bytes,bytes});
            p.Run(jobs,out.data()+1);
            assert(out.front()==0x5a && out.back()==0x5a);
            for (const auto& j:jobs)
                for (u64 i=0;i<j.bytes;++i)
                    assert(out[1+j.at+i]==static_cast<u8>((j.gpu+i)*31u));
            assert(p.TakeFailures()==0);
        }
        for (unsigned n=0;n<180;++n) {
            size_t size=(n%3==0?4096:65536)+(n%13);
            if (n >= 150) size = n % 2 ? 32768 : 131072;
            unsigned count=4+n%5;
            std::vector<SnapshotCopyPool::Job> jobs;
            std::vector<u8> out(size*count,0x5a);
            if (n >= 150 && n % 2) count += 8;
            out.resize(size*count,0x5a);
            for (unsigned j=0;j<count;++j)
                jobs.push_back({u64(n)*100003+j*101,size*j,n >= 150 && n % 5 == 0 && j == 1 ? 0 : size});
            p.Run(jobs,out.data());
            for (const auto& j:jobs)
                for (u64 i=0;i<size;++i)
                    assert(out[j.at+i] == (i < j.bytes ? static_cast<u8>((j.gpu+i)*31u) : 0x5a));
            if (n >= 150) std::vector<SnapshotCopyPool::Job>{}.swap(jobs); // no live worker can still read the borrowed list
            assert(p.TakeFailures()==0);
        }
    }
}
''')
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', *pool_flags, '-Wall', '-Wextra',
                        '-Werror', '-pthread', str(snap), '-o', str(root / 'snapshot_test')], check=True, timeout=120)
        for workers in ('0','1','2','3'):
            env_snap = dict(os.environ, KARTRECOMP_SNAP_THREADS=workers, KARTRECOMP_UPLOAD_THREADS=workers)
            subprocess.run([str(root / 'snapshot_test')], env=env_snap, check=True, timeout=120)
        print('Copy pool tests PASS (mock memory, 800 upload and 1472 snapshot batches)')
        if sanitizer:
            print('Copy pool sanitizer PASS: ' + sanitizer)
            return
        assert source.count('predecoded_bytes -= ') == 2
        assert source.count('predecoded_bytes += ') == 1
        assert 'predecoded_bytes -= entry.tex.output.capacity();' in source
        assert 'predecoded_bytes -= it->second.tex.output.capacity();' in source
        assert 'predecoded_bytes += it->second.tex.output.capacity();' in source
        assert 'const size_t chunk = batch_limit;' in source
        assert 'predecoded.contains(job.first)' in source
        mem_begin = source.index('static u32 BoundedMemorySetting(')
        mem_end = source.index('\nstruct DescriptorRef', mem_begin)
        mem_test = root / 'memory_test.cpp'
        mem_test.write_text(r'''
#include <cstdint>
#include <cassert>
#include <limits>
#include <initializer_list>
using u32 = std::uint32_t;
using u64 = std::uint64_t;
''' + source[mem_begin:mem_end] + r'''
int main() {
    assert(BoundedMemorySetting(nullptr,16,16)==16);
    for (auto s : {"","0","-1","+4"," 4","4 ","4x","17","99999999999999999999"})
        assert(BoundedMemorySetting(s,16,16)==16);
    assert(BoundedMemorySetting("1",16,16)==1);
    assert(BoundedMemorySetting("4",16,16)==4);
    assert(BoundedMemorySetting("016",16,16)==16);
    assert(BoundedMemorySetting("128",700,700)==128);
    assert(BoundedMemorySetting("701",700,700)==700);
    for (u64 cap=0;cap<65;++cap)
        for (u64 used=0;used<70;++used)
            for (u64 n=0;n<70;++n)
                assert(FitsPredecodeBudget(used,n,cap)==(used+n<=cap));
    const auto max=std::numeric_limits<u64>::max();
    assert(FitsPredecodeBudget(max-1,1,max));
    assert(!FitsPredecodeBudget(max-1,2,max));
    assert(!FitsPredecodeBudget(max,1,max));
    assert(!FitsPredecodeBudget(max,0,max-1));
}
''')
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(mem_test), '-o', str(root / 'memory_test')], check=True)
        subprocess.run([str(root / 'memory_test')], check=True)
        # Compile the actual patched selector; this isolates layout guards
        # from the full Vulkan build and pinned upstream unswizzler.
        begin = source.index('static size_t BlockLinearOutputBytes(')
        end = source.index('\n}', begin) + 2
        block_size_test = root / 'block_size.cpp'
        block_size_test.write_text(r'''
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <vector>
using u32 = std::uint32_t;
namespace VideoCore::Surface {
enum class PixelFormat { Rgba, Bc, Astc, NonPowerOfTwo, Unmapped };
u32 BytesPerBlock(PixelFormat f) {
    switch (f) {
    case PixelFormat::Rgba: return 4;
    case PixelFormat::Bc: return 16;
    case PixelFormat::Astc: return 16;
    case PixelFormat::NonPowerOfTwo: return 12;
    default: return 0;
    }
}
bool IsPixelFormatASTC(PixelFormat f) { return f == PixelFormat::Astc; }
}
namespace VideoCommon {
enum class ImageType { e2D, e3D, Linear };
struct ImageInfo {
    ImageType type = ImageType::e2D;
    struct { int levels = 1, layers = 1; } resources;
    struct { u32 width = 1024, height = 1024, depth = 1; } size;
    VideoCore::Surface::PixelFormat format = VideoCore::Surface::PixelFormat::Rgba;
};
static unsigned calls = 0;
static u32 decoder_bytes = 4u << 20;
u32 CalculateUnswizzledSizeBytes(const ImageInfo&) { ++calls; return decoder_bytes; }
}
''' + source[begin:end] + r'''
int main() {
    using namespace VideoCommon;
    using VideoCore::Surface::PixelFormat;
    constexpr size_t guest = 4u << 20, old_bytes = 2 * guest + 4096;
    const ImageInfo normal{};
    assert(BlockLinearOutputBytes(normal, guest) == guest);
    auto bc = normal;
    bc.format = PixelFormat::Bc;
    bc.resources.levels = 13;
    decoder_bytes = 1280;
    assert(BlockLinearOutputBytes(bc, guest) == 1280);
    decoder_bytes = 0;
    assert(BlockLinearOutputBytes(normal, guest) == old_bytes);
    decoder_bytes = guest + 1;
    assert(BlockLinearOutputBytes(normal, guest) == old_bytes);
    assert(calls == 4);
    auto rejected = [&](auto mutate) {
        auto info = normal;
        mutate(info);
        assert(BlockLinearOutputBytes(info, guest) == old_bytes);
        assert(calls == 4);
    };
    rejected([](auto& i) { i.type = ImageType::e3D; });
    rejected([](auto& i) { i.type = ImageType::Linear; });
    rejected([](auto& i) { i.resources.layers = 2; });
    rejected([](auto& i) { i.resources.levels = 0; });
    rejected([](auto& i) { i.resources.levels = 14; });
    rejected([](auto& i) { i.size.width = 0; });
    rejected([](auto& i) { i.size.height = 4097; });
    rejected([](auto& i) { i.size.depth = 2; });
    rejected([](auto& i) { i.format = PixelFormat::Astc; });
    rejected([](auto& i) { i.format = PixelFormat::NonPowerOfTwo; });
    rejected([](auto& i) { i.format = PixelFormat::Unmapped; });
}
''')
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(block_size_test), '-o', str(root / 'block_size_test')], check=True)
        subprocess.run([str(root / 'block_size_test')], check=True)
        tiled = source[source.index('    DecodedTexture DecodeTexture('):
                       source.index('    void ApplyTexturePack(')]
        assert tiled.index('BlockLinearOutputBytes(info, d.guest_size)') < tiled.index('VideoCommon::UnswizzleImage')
        assert tiled.index('make_unique_for_overwrite<u8[]>') < tiled.index('ReadGpuMemory(tic.Address()')
        assert tiled.index('return d;', tiled.index('ReadGpuMemory(tic.Address()')) < tiled.index('TextureContentHash(input.data(), input.size(), true)')
        hash_start = source.index('    static bool RechecksSampledTexture(')
        hash_end = source.index('    /// CPU half of a texture upload;', hash_start)
        hash_fixture = (ROOT / 'tests/large_texture_hash_fixture.cpp').read_text()
        hash_test = root / 'large_texture_hash.cpp'
        hash_test.write_text(hash_fixture.replace('/* EXACT_TEXTURE_HASH */', source[hash_start:hash_end]))
        hash_exe = root / 'large_texture_hash'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(hash_test), '-o', str(hash_exe)], check=True)
        subprocess.run([str(hash_exe)], check=True)
        assert '!RechecksSampledTexture(tex.guest_size)' in source
        assert 'd.content_hash = TextureContentHash(wide_input.get(), d.guest_size, false);' in source
        reader_begin = second.index('+bool ReadGpu(State&')
        reader_end = second.index('\n+}', reader_begin) + 3
        reader = '\n'.join(line[1:] for line in second[reader_begin:reader_end].splitlines())
        reader_test = root / 'gpu_reader.cpp'
        tc_start = source.index('            const size_t check_bytes = it->second.guest_size;')
        tc_end = source.index('            if (HashBytes(now, check_bytes)', tc_start)
        scratch_begin = source.index('    std::unique_ptr<u8[]> tex_check_scratch;')
        scratch_end = source.index('    u64 textures_uploaded', scratch_begin)
        reader_fixture = (ROOT / 'tests/texture_input_fixture.cpp').read_text()
        reader_test.write_text(reader_fixture.replace('/* PATCHED_GPU_READER */', reader)
                               .replace('/* CHECK_SCRATCH_MEMBERS */', source[scratch_begin:scratch_end])
                               .replace('/* CHECK_SCRATCH_READ */', source[tc_start:tc_end]))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-pthread', str(reader_test), '-o', str(root / 'gpu_reader_test')], check=True)
        subprocess.run([str(root / 'gpu_reader_test')], check=True)
        linear = source[source.index('    void DecodeLinearTexture('):
                        source.index('    SampledTexture UploadTextureInner(')]
        assert linear.index('TextureContentHash(input.data(), input.size(), false)') < linear.index('PackLinearRows(d.output, input, pitch, row_bytes, rows);')
        assert 'DecodeLinearTexture(tic, d);\n            return d;' in source
        assert 'return d;' not in linear
        assert 'c.buffer_size = d.output.size();' in linear
        assert 'd.host_size = d.output.size();' in linear
        pack_begin = source.index('static void PackLinearRows(')
        pack_end = source.index('\n}', pack_begin) + len('\n}')
        pack_test = root / 'linear_test.cpp'
        pack_test.write_text(r'''
#include <vector>
#include <cstdint>
#include <cstddef>
#include <cstring>
#include <utility>
#include <cassert>
using u8 = std::uint8_t;
using u32 = std::uint32_t;
''' + source[pack_begin:pack_end] + r'''
int main() {
    for (u32 width : {0u,1u,3u,16u,31u,64u,255u,640u,2560u,4096u}) {
        for (u32 rows : {0u,1u,2u,7u,32u,360u}) {
            for (u32 padding : {0u,1u,7u,64u,256u,1024u}) {
                const u32 pitch = width + padding;
                std::vector<u8> input(static_cast<size_t>(pitch)*rows);
                for (size_t i=0; i<input.size(); ++i) input[i] = static_cast<u8>(i*131u + i/7u);
                std::vector<u8> expected(static_cast<size_t>(width)*rows);
                for (u32 y=0; y<rows; ++y)
                    for (u32 x=0; x<width; ++x)
                        expected[static_cast<size_t>(y)*width+x] = input[static_cast<size_t>(y)*pitch+x];
                // Empty output is the decode path; nonempty output checks
                // the helper still overwrites a reused destination correctly.
                for (bool prefilled : {false, true}) {
                    auto work = input;
                    const auto* original = work.data();
                    const auto capacity = work.capacity();
                    std::vector<u8> output(prefilled ? 17u : 0u, 0xAA);
                    PackLinearRows(output, work, pitch, width, rows);
                    assert(output == expected);
                    if (!expected.empty()) {
                        const bool reuse = !padding || capacity - expected.size() <= expected.size()/8;
                        assert((output.data() == original) == reuse);
                    }
                }
            }
        }
    }
    // Largest permitted packed payload: no second 64 MiB allocation.
    std::vector<u8> input(64u<<20, 0xD5), output;
    auto* original = input.data();
    PackLinearRows(output, input, 8192, 8192, 8192);
    assert(output.data() == original && output.size() == (64u<<20));
    assert(output.front() == 0xD5 && output.back() == 0xD5);
    // 32 MiB packed payload with 64-byte pitch padding: reuse the input
    // and avoid allocating another 32 MiB of transient CPU-side storage.
    std::vector<u8> padded(static_cast<size_t>(4160)*8192, 0x5a), packed;
    original = padded.data();
    PackLinearRows(packed, padded, 4160, 4096, 8192);
    assert(packed.data() == original && packed.size() == (32u<<20));
    assert(packed.front() == 0x5a && packed.back() == 0x5a);
}
''')
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(pack_test), '-o', str(root / 'linear_test')], check=True)
        subprocess.run([str(root / 'linear_test')], check=True)
        decode_test = root / 'linear_decode_test.cpp'
        decode_fixture = (ROOT / 'tests/linear_texture_fixture.cpp').read_text()
        decode_test.write_text(decode_fixture.replace('/* ROW_HELPERS */', source[pack_begin:pack_end])
                               .replace('/* HASH_POLICY */', source[hash_start:hash_end])
                               .replace('/* LINEAR_DECODER */', linear))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(decode_test), '-o', str(root / 'linear_decode_test')], check=True)
        subprocess.run([str(root / 'linear_decode_test')], check=True)
        assert 'draw_dynamic.valid = 0;\n            InvalidateDrawDescriptorSet();' in source
        assert source.count('if (draw_dynamic.') == 4
        dyn_begin = source.index('struct DrawDynamicState {')
        dyn_end = source.index('\n};', dyn_begin) + len('\n};')
        dyn_test = root / 'dynamic_test.cpp'
        dyn_test.write_text(r'''
#include <array>
#include <bit>
#include <cassert>
#include <cstdlib>
#include <cstdint>
#include <cstddef>
using u32 = std::uint32_t;
struct VkViewport { float x,y,width,height,minDepth,maxDepth; };
struct VkRect2D {
    struct { int x,y; } offset;
    struct { u32 width,height; } extent;
};
''' + source[dyn_begin:dyn_end] + r'''
int main() {
    DrawDynamicState s;
    VkViewport v{0,0,1280,-720,0,1};
    VkRect2D sc{{0,0},{1280,720}};
    float bias[3]{0,0,1};
    float blend[4]{0,0,0,1};
    const bool force = std::getenv("KARTRECOMP_NATIVE_NO_BIND_REUSE") != nullptr;
    unsigned calls = 0;
    for (int i=0; i<1000; ++i) {
        calls += s.Viewport(v); calls += s.Scissor(sc);
        calls += s.Bias(bias); calls += s.Blend(blend);
    }
    assert(calls == (force ? 4000u : 4u));
    v.x = -0.0f; assert(s.Viewport(v)); assert(s.Viewport(v) == force);
    v.minDepth = 1.0f; assert(s.Viewport(v));
    sc.offset.x = -1; assert(s.Scissor(sc)); assert(s.Scissor(sc) == force);
    sc.extent.height = 480; assert(s.Scissor(sc));
    bias[2] = -1; assert(s.Bias(bias)); assert(s.Bias(bias) == force);
    blend[3] = 0.5f; assert(s.Blend(blend)); assert(s.Blend(blend) == force);
    blend[0] = std::bit_cast<float>(0x7fc00001u); assert(s.Blend(blend));
    blend[0] = std::bit_cast<float>(0x7fc00002u); assert(s.Blend(blend));
    s.valid = 0;
    assert(s.Viewport(v) && s.Scissor(sc) && s.Bias(bias) && s.Blend(blend));
    assert(s.valid == 15);
}
''')
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(dyn_test), '-o', str(root / 'dynamic_test')], check=True)
        dyn_env = dict(os.environ)
        dyn_env.pop('KARTRECOMP_NATIVE_NO_BIND_REUSE', None)
        subprocess.run([str(root / 'dynamic_test')], env=dyn_env, check=True)
        dyn_env['KARTRECOMP_NATIVE_NO_BIND_REUSE'] = '1'
        subprocess.run([str(root / 'dynamic_test')], env=dyn_env, check=True)
        assert 'BindDrawDescriptorSet(prog->layout, set);' in source
        assert 'if (prog->push) {\n            PushDrawDescriptors(prog->layout, writes);' in source
        allocated_begin = source.index('    static void BuildAllocatedDescriptorKey(')
        allocated_end = source.index('    void PushDrawDescriptors(', allocated_begin)
        allocated_definition = source[allocated_begin:allocated_end]
        assert 'put(w.descriptorCount);' in allocated_definition
        assert 'sizeof(VkDescriptorImageInfo)' not in allocated_definition
        assert source.index('BuildAllocatedDescriptorKey(key, prog->set_layout, writes);') < source.index(
            'if (const auto it = descriptor_cache.find(key);')
        desc_begin = source.index('    void BindDrawDescriptorSet(')
        desc_end = source.index('    // Only ordinary consecutive pushes', desc_begin)
        desc_helpers = source[desc_begin:desc_end]
        desc_test = root / 'desc_test.cpp'
        desc_test.write_text(r'''
#include <cassert>
#include <cstdlib>
#include <string>
using VkPipeline = unsigned;
using VkPipelineLayout = unsigned;
using VkDescriptorSet = unsigned;
constexpr unsigned VK_PIPELINE_BIND_POINT_GRAPHICS = 1;
constexpr unsigned VK_NULL_HANDLE = 0;
struct Harness {
    unsigned cmd = 1;
    VkPipeline last_draw_pipeline = 0;
    struct { unsigned valid = 0; } draw_dynamic;
    VkPipelineLayout last_draw_descriptor_layout = 0;
    VkDescriptorSet last_draw_descriptor_set = 0;
    std::string last_push_descriptor_key;
    struct Api {
        unsigned pipeline_calls = 0, descriptor_calls = 0;
        void vkCmdBindPipeline(unsigned, unsigned, VkPipeline) { ++pipeline_calls; }
        void vkCmdBindDescriptorSets(unsigned, unsigned, VkPipelineLayout, unsigned,
                                     unsigned, const VkDescriptorSet*, unsigned, const void*) {
            ++descriptor_calls;
        }
    } vk;
''' + desc_helpers + r'''
};
int main() {
    Harness h;
    const bool force = std::getenv("KARTRECOMP_NATIVE_NO_BIND_REUSE") != nullptr;
    for (unsigned i = 0; i < 1000; ++i) {
        h.BindDrawPipeline(10); h.BindDrawDescriptorSet(20, 30);
    }
    assert(h.vk.descriptor_calls == (force ? 1000u : 1u));
    unsigned before = h.vk.descriptor_calls;
    h.BindDrawDescriptorSet(20, 31);
    h.BindDrawDescriptorSet(21, 31);
    h.InvalidateDrawDescriptorSet();
    h.BindDrawDescriptorSet(21, 31);
    h.BindDrawPipeline(11);
    h.BindDrawDescriptorSet(21, 31);
    h.last_draw_pipeline = 0;
    h.BindDrawPipeline(11);
    h.BindDrawDescriptorSet(21, 31);
    assert(h.vk.descriptor_calls == before + 5);
}
''')
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(desc_test), '-o', str(root / 'desc_test')], check=True)
        desc_env = dict(os.environ)
        desc_env.pop('KARTRECOMP_NATIVE_NO_BIND_REUSE', None)
        subprocess.run([str(root / 'desc_test')], env=desc_env, check=True)
        desc_env['KARTRECOMP_NATIVE_NO_BIND_REUSE'] = '1'
        subprocess.run([str(root / 'desc_test')], env=desc_env, check=True)
        begin = source.index('    void BindDrawPipeline(')
        end = source.index('\n    }', begin) + len('\n    }')
        binder = source[begin:end]
        outside = source[:begin] + source[end:]
        assert outside.count('BindDrawPipeline(pipeline);') == 1
        outside_lines = outside.splitlines()
        for needle in ('vk.vkCmdBeginRendering(cmd,', 'vk.vkCmdEndRendering(cmd)',
                       'vk.vkBeginCommandBuffer(cmd,',
                       'vk.vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_GRAPHICS,'):
            for i, line in enumerate(outside_lines):
                if needle in line:
                    assert outside_lines[i - 1].strip() == 'last_draw_pipeline = VK_NULL_HANDLE;', line
        bind_test = root / 'bind_test.cpp'
        bind_test.write_text(r'''
#include <cassert>
#include <cstdlib>
using VkPipeline = unsigned;
constexpr unsigned VK_PIPELINE_BIND_POINT_GRAPHICS = 1;
constexpr unsigned VK_NULL_HANDLE = 0;
struct Harness {
    unsigned cmd = 1;
    VkPipeline last_draw_pipeline = 0;
    struct { unsigned valid = 0; } draw_dynamic;
    void InvalidateDrawDescriptorSet() {}
    struct Api {
        unsigned calls = 0;
        VkPipeline bound = 0;
        void vkCmdBindPipeline(unsigned, unsigned, VkPipeline p) { ++calls; bound = p; }
    } vk;
''' + binder + r'''
};
int main() {
    Harness h;
    const bool force = std::getenv("KARTRECOMP_NATIVE_NO_BIND_REUSE") != nullptr;
    for (unsigned i = 0; i < 1000; ++i) h.BindDrawPipeline(10);
    assert(h.vk.calls == (force ? 1000u : 1u));
    assert(h.vk.bound == 10);
    h.BindDrawPipeline(11);
    h.BindDrawPipeline(10);
    unsigned before = h.vk.calls;
    h.last_draw_pipeline = VK_NULL_HANDLE;
    h.BindDrawPipeline(10);
    assert(h.vk.calls == before + 1 && h.vk.bound == 10);
    h.cmd = 2;
    h.last_draw_pipeline = VK_NULL_HANDLE;
    h.BindDrawPipeline(10);
    assert(h.vk.calls == before + 2);
}
''')
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(bind_test), '-o', str(root / 'bind_test')], check=True)
        env_bind = dict(os.environ)
        env_bind.pop('KARTRECOMP_NATIVE_NO_BIND_REUSE', None)
        subprocess.run([str(root / 'bind_test')], env=env_bind, check=True)
        env_bind['KARTRECOMP_NATIVE_NO_BIND_REUSE'] = '1'
        subprocess.run([str(root / 'bind_test')], env=env_bind, check=True)
        assert 'highest = HighestIndex16(index_data, count);' in source
        begin = source.index('static u32 HighestIndex16(')
        end = source.index('\n}', begin) + len('\n}')
        scan = source[begin:end]
        headers = r'''
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <vector>
#include <random>
#include <cassert>
#if defined(__x86_64__) || defined(_M_X64)
#include <emmintrin.h>
#endif
using u8 = std::uint8_t;
using u16 = std::uint16_t;
using u32 = std::uint32_t;
'''
        cases = r'''
int main() {
    std::mt19937 rng(31337);
    std::vector<u16> v(4097);
    for (size_t n = 0; n < 4097; n += n < 257 ? 1 : 31) {
        for (int mode = 0; mode < 5; ++mode) {
            for (size_t j = 0; j < n; ++j) {
                v[j] = mode == 0 ? static_cast<u16>(-1) : mode == 1 ? 0 :
                       mode == 2 ? static_cast<u16>(rng()) :
                       mode == 3 ? static_cast<u16>((j % 3) ? -1 : rng()) : static_cast<u16>(j);
            }
            u32 expected = 0;
            for (size_t j = 0; j < n; ++j)
                if (v[j] != 0xFFFF) expected = std::max<u32>(expected, v[j]);
            for (size_t offset = 0; offset < 16; ++offset) {
                std::vector<u8> b(n * sizeof(u16) + offset + 1);
                std::memcpy(b.data() + offset, v.data(), n * sizeof(u16));
                assert(HighestIndex16(b.data() + offset, n) == expected);
            }
        }
    }
    // Boundary across the signed 16-bit range and restart sentinel.
    const u16 edge[] = {0, 32767, 32768, 65534, 65535};
    std::vector<u16> repeated;
    for (int i = 0; i < 19; ++i) repeated.insert(repeated.end(), edge, edge + 5);
    assert(HighestIndex16(reinterpret_cast<const u8*>(repeated.data()), repeated.size()) == 65534);
}
'''
        for variant, body in [('native', scan), ('scalar', scan.replace(
                '#if defined(__x86_64__) || defined(_M_X64)', '#if 0'))]:
            scan_test = root / ('scan_' + variant + '.cpp')
            scan_test.write_text(headers + body + cases)
            subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                            '-Werror', str(scan_test), '-o', str(root / ('scan_' + variant))], check=True)
            subprocess.run([str(root / ('scan_' + variant))], check=True)
        assert source.count('ring_head = flight * (ring_size / kFlights);') == 1
        assert 'ring_head = flight * (ring_size / kFlights);\n        zero_vertex_offset.reset();' in source
        assert source.count('ZeroVertexOffset()') == 2
        assert 'GrowIndexScratch(index_scratch, bytes);' in source
        assert 'WidenIndices8(index_data, ring_ptr + *wide, count)' in source
        assert 'CopyIndices32(index_data, ring_ptr + *raw, count)' in source
        assert 'index_wide' not in source
        # Test the exact helpers with an in-memory bump allocator. No GPU is
        # involved; this checks the reuse, reset, failure and active prefix.
        begin = source.index('    std::optional<u64> ZeroVertexOffset()')
        end = source.index('    static bool ReadOnlyReuse()', begin)
        scratch_test = root / 'scratch_test.cpp'
        scratch_test.write_text(r'''
#include <array>
#include <cassert>
#include <cstdint>
#include <cstring>
#include <optional>
#include <vector>
using u64 = std::uint64_t;
using u8 = std::uint8_t;
struct Harness {
    std::array<u8, 256> ring{};
    u8* ring_ptr = ring.data();
    u64 head = 0;
    unsigned allocations = 0;
    std::optional<u64> zero_vertex_offset;
    std::optional<u64> Allocate(u64 size, u64 align) {
        ++allocations;
        const u64 at = (head + align - 1) & ~(align - 1);
        if (at + size > ring.size()) return std::nullopt;
        head = at + size;
        return at;
    }
''' + source[begin:end] + r'''
};
int main() {
    Harness h;
    h.ring.fill(0xAB);
    assert(h.ZeroVertexOffset() == 0);
    for (int i = 0; i < 1000; ++i) assert(h.ZeroVertexOffset() == 0);
    assert(h.allocations == 1 && h.head == 64);
    for (unsigned i = 0; i < 64; ++i) assert(h.ring[i] == 0);
    assert(h.ring[64] == 0xAB);
    h.zero_vertex_offset.reset(); h.head = 128;
    assert(h.ZeroVertexOffset() == 128);
    assert(h.allocations == 2);
    for (unsigned i = 128; i < 192; ++i) assert(h.ring[i] == 0);
    h.zero_vertex_offset.reset(); h.head = 240;
    assert(!h.ZeroVertexOffset() && !h.zero_vertex_offset);
    h.head = 0; assert(h.ZeroVertexOffset() == 0);
    std::vector<u8> narrow(128, 42);
    auto* p = narrow.data();
    for (unsigned count : {1u, 64u, 128u, 3u, 127u}) {
        Harness::GrowIndexScratch(narrow, count);
        assert(narrow.data() == p && narrow.size() == 128);
        for (unsigned i = 0; i < count; ++i) assert(narrow[i] == 42);
    }
    Harness::GrowIndexScratch(narrow, 4096);
    assert(narrow.size() == 4096);
}
''')
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(scratch_test), '-o', str(root / 'scratch_test')], check=True)
        subprocess.run([str(root / 'scratch_test')], check=True)
        member = next(line.strip() for line in source.splitlines() if 'size_t draw_image_elements = 0;' in line)
        count_end = source.index('entry.draw_image_elements += list[i].count;') + len('entry.draw_image_elements += list[i].count;')
        count_begin = source.rindex('if (type == VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER)', 0, count_end)
        reserve = next(line.strip() for line in source.splitlines() if 'image_infos.reserve(prog->draw_image_elements)' in line)
        assert source.count('image_infos.push_back(ResolveTexture(st, nvn_stage, td, e));') == 1
        reserve_fixture = (ROOT / 'tests/draw_image_reserve_fixture.cpp').read_text()
        reserve_test = root / 'draw_image_reserve_test.cpp'
        reserve_test.write_text(reserve_fixture.replace('/* EXACT_DRAW_IMAGE_COUNT */', member)
                                .replace('/* EXACT_COUNT_ACCUMULATION */', source[count_begin:count_end])
                                .replace('/* EXACT_DRAW_IMAGE_RESERVE */', reserve))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(reserve_test), '-o', str(root / 'draw_image_reserve_test')], check=True)
        subprocess.run([str(root / 'draw_image_reserve_test')], check=True)
        assert 'image_total += d.count;' not in source
        finish_call = 'FinishStageBytecode(entry.stages.back().spirv, t.spirv, t.spirv_xfb, keep_frame_spirv);'
        assert source.count(finish_call) == 1
        finish_at = source.index(finish_call)
        stage_begin = source.index('auto& t = translated[si];')
        for previous_consumer in ('smci.pCode = t.spirv.data();', 'shader_module_reuse.Acquire(t.spirv,',
                                  'KARTRECOMP_OBJMV_DUMP', 'KARTRECOMP_SPV_DUMP',
                                  'xci.pCode = t.spirv_xfb.data();',
                                  'vk.vkCreateShaderModule(device, &xci'):
            assert previous_consumer in source[stage_begin:finish_at]
        stage_end = source.index('VkDescriptorSetLayoutCreateInfo dslci', finish_at)
        assert 't.spirv' not in source[finish_at + len(finish_call):stage_end]
        begin = source.index('void FinishStageBytecode(')
        end = source.index('\n}', begin) + len('\n}')
        lifetime_fixture = (ROOT / 'tests/shader_bytecode_lifetime_fixture.cpp').read_text()
        lifetime_test = root / 'shader_bytecode_lifetime_fixture.cpp'
        lifetime_test.write_text(lifetime_fixture.replace('/* EXACT_FINISH_STAGE */', source[begin:end]))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(lifetime_test), '-o', str(root / 'shader_bytecode_lifetime_test')], check=True)
        subprocess.run([str(root / 'shader_bytecode_lifetime_test')], check=True)
        # Exercise the actual dump-retention predicate in a fresh process for
        # each combination, including empty/zero values (conservative retention).
        begin = source.index('bool KeepFrameDumpSpirv() {')
        end = source.index('\n}', begin) + len('\n}')
        retain_test = root / 'retain_test.cpp'
        retain_test.write_text('#include <cstdlib>\n' + source[begin:end] +
                               '\nint main() { return KeepFrameDumpSpirv() ? 1 : 0; }\n')
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(retain_test), '-o', str(root / 'retain_test')], check=True)
        switches = ('KARTRECOMP_NATIVE_DUMP', 'KARTRECOMP_NATIVE_DUMP_ON_FS',
                    'KARTRECOMP_DUMP_MULTI_TONEMAP')
        env = {k: v for k, v in os.environ.items() if k not in switches}
        for mask in range(8):
            for value in ('', '0', '1'):
                case = dict(env)
                case.update({k: value for i, k in enumerate(switches) if mask & (1 << i)})
                result = subprocess.run([str(root / 'retain_test')], env=case)
                assert result.returncode == bool(mask)
        assert source.count('static void WritePipelineRecord(') == 1
        assert source.count('WritePipelineRecord(line);') == 1
        # Compile the exact snapshot type against minimal stand-ins for its
        # dependencies, with the original DrawState declaration.
        start = source.index('    struct PipelineWalkState {')
        stop = source.index('\n    };', source.index('    struct DrawState :', start)) + len('\n    };')
        draw_state = source[start:stop]
        start = source.index('    struct PipelineState {')
        stop = source.index('\n    };', start) + len('\n    };')
        snapshot = source[start:stop]
        arena_begin = source.index('    template <class T>\n    class PipelineVertexArena')
        arena_end = source.index('\n    };', arena_begin) + len('\n    };')
        state_test = root / 'state_test.cpp'
        state_test.write_text(r'''
#include <algorithm>
#include <array>
#include <memory>
#include <span>
#include <cassert>
#include <cstdint>
#include <vector>
#include <cstdio>
using u64 = std::uint64_t;
using u32 = std::uint32_t;
using s32 = std::int32_t;
struct Image {};
using VkFormat = int;
''' + draw_state + '\n' + snapshot + '\n' + source[arena_begin:arena_end] + r'''
int main() {
    Image a, b;
    DrawState st;
    st.depth_stencil = 123;
    st.color = 456;
    st.channel_mask = 789;
    st.blend = {1,2,3,4,5,6,7,8};
    st.polygon = 5;
    st.polygon_offset = 4;
    st.depth_clamp = true;
    st.colors = {&a, nullptr, &b};
    st.color_formats = {1,2,3};
    st.depth = &b;
    std::array<Image*, 8> seed_colors;
    std::array<VkFormat, 8> seed_formats;
    PipelineVertexArena<Image*> colors{seed_colors};
    PipelineVertexArena<VkFormat> formats{seed_formats};
    st.storage[5][15].address = 0x12345678;
    PipelineWalkState walk = st;
    PipelineState snap{walk, colors.Keep(walk.colors), formats.Keep(walk.color_formats)};
    assert(walk.colors.data() != st.colors.data());
    assert(walk.color_formats.data() != st.color_formats.data());
    walk.color = 0;
    walk.colors.clear();
    assert(st.color == 456 && st.colors.size() == 3);
    assert(st.storage[5][15].address == 0x12345678);
    static_assert(sizeof(DrawState) - sizeof(PipelineWalkState) >= 6000);
    std::printf("Pipeline walk state: %zu -> %zu bytes (excludes vector allocations)\n",
                sizeof(DrawState), sizeof(PipelineWalkState));
    assert(snap.depth_stencil == st.depth_stencil && snap.color == st.color);
    assert(snap.channel_mask == st.channel_mask && snap.blend == st.blend);
    assert(snap.polygon == st.polygon && snap.polygon_offset == st.polygon_offset);
    assert(snap.depth_clamp == st.depth_clamp && snap.depth == st.depth);
    assert(std::equal(snap.colors.begin(), snap.colors.end(), st.colors.begin(), st.colors.end()));
    assert(std::equal(snap.color_formats.begin(), snap.color_formats.end(),
                      st.color_formats.begin(), st.color_formats.end()));
    decltype(st.colors){}.swap(st.colors);
    decltype(st.color_formats){}.swap(st.color_formats);
    st.depth = nullptr; st.blend.fill(0);
    assert(snap.colors.size() == 3 && snap.colors[0] == &a && snap.colors[1] == nullptr);
    assert(snap.color_formats.size() == 3 && snap.color_formats[2] == 3);
    assert(snap.depth == &b && snap.blend[7] == 8);
    static_assert(sizeof(PipelineState) < sizeof(DrawState));
    std::printf("Snapshot object bytes: %zu -> %zu (excludes vector allocations)\n",
                sizeof(DrawState), sizeof(PipelineState));
}
''')
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(state_test), '-o', str(root / 'state_test')], check=True)
        subprocess.run([str(root / 'state_test')], check=True)
        assert 'ComputeVertexLayout(' not in source
        assert 'CachedVertexLayout(it->second.stages.front(), st);' in source
        assert '*j.result = CreatePipeline(*j.prog, j.st, j.topology, j.attrs, j.binds);' in source
        assert 'cbs.attachmentCount = color_count;' in source
        assert 'prci.colorAttachmentCount = color_count;' in source
        # Exercise the actual attachment count expression for the complete
        # supported range, including zero attachments, motion and >8 inputs.
        count_line = next(line.strip() for line in source.splitlines()
                          if line.strip().startswith('const u32 color_count = motion ?'))
        count_test = root / 'count_test.cpp'
        count_test.write_text(r'''
#include <algorithm>
#include <array>
#include <cassert>
#include <cstdint>
#include <vector>
using u32 = std::uint32_t;
int main() {
    struct State { std::vector<int> colors; } st;
    std::array<int, 8> color_formats{};
    for (bool motion : {false, true}) {
        for (unsigned n = 0; n <= 16; ++n) {
            st.colors.resize(n);
''' + count_line + r'''
            unsigned expected = 0;
            for (std::size_t i = 0; i < st.colors.size() && i < 8 && !motion; ++i) ++expected;
            assert(color_count == expected);
        }
    }
}
''')
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(count_test), '-o', str(root / 'count_test')], check=True)
        subprocess.run([str(root / 'count_test')], check=True)
        # Structural lifetime regression checks, not a Vulkan or ASTC execution test.
        decode = source[source.index('    DecodedTexture DecodeTexture('):
                        source.index('    void ApplyTexturePack(')]
        assert decode.count('std::make_unique_for_overwrite<u8[]>(') == 1
        assert decode.index('std::make_unique_for_overwrite<u8[]>(') < decode.index('d.copies = VideoCommon::UnswizzleImage(')
        assert 'tic.Address(), info, input, d.output);\n        }\n        for' in decode
        assert decode.index('d.copies = VideoCommon::UnswizzleImage(') < decode.index('std::vector<u8> rgba(total)')
        upload = source[source.index('    SampledTexture CreateTexture('):
                        source.index('    void CopyBufferToTexture(')]
        upload_setup = upload[:upload.index('        const VkImageSubresourceRange all')]
        upload_setup += '        CheckSubmission(src_buffer, src_offset, tex, copies);\n        return tex;\n    }\n'
        rollback_fixture = (ROOT / 'tests/upload_rollback_fixture.cpp').read_text()
        rollback_test = root / 'upload_rollback.cpp'
        rollback_test.write_text(rollback_fixture.replace('/* EXACT_UPLOAD_SETUP */', upload_setup))
        rollback_exe = root / 'upload_rollback'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(rollback_test), '-o', str(rollback_exe)], check=True)
        subprocess.run([str(rollback_exe)], check=True, timeout=120)
        print('Failed sampled texture upload rollback: ring and dedicated staging PASS')
        release = upload.index('std::vector<u8>{}.swap(d.output);')
        assert upload.index('std::memcpy(ring_ptr + *staging, d.output.data(), host_size)') < release
        assert upload.index('CreateStaging(d.output.data(), host_size)') < release
        assert upload.index('return tex; // ok=false with a format: retry next frame') < release
        assert release < upload.index('vk.vkCreateImage(')
        assert 'd.output' not in upload[release + len('std::vector<u8>{}.swap(d.output);'):]
        regions_begin = upload.index('        std::array<VkBufferImageCopy, 16> inline_regions;')
        regions_end = upload.index('        Barrier(tex.image, all, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_IMAGE_LAYOUT_GENERAL);', regions_begin)
        regions_fixture = (ROOT / 'tests/texture_regions_fixture.cpp').read_text()
        regions_test = root / 'texture_regions_test.cpp'
        regions_test.write_text(regions_fixture.replace('/* EXACT_REGIONS */', upload[regions_begin:regions_end]))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(regions_test), '-o', str(root / 'texture_regions_test')], check=True)
        subprocess.run([str(root / 'texture_regions_test')], check=True)
        assert source.count('ProgramLookupKey(') == 3
        assert 'programs.find(ProgramKey(' not in source
        assert 'std::string key = PipelineKey(' not in source
        assert 'queued_attrs.Keep(layout.attrs), queued_binds.Keep(layout.binds)' in source
        begin = source.index('    static void PipelineKeyInto(')
        end = source.index('\n    }', begin) + len('\n    }')
        pipeline_fixture = (ROOT / 'tests/pipeline_key_fixture.cpp').read_text()
        pipeline_test = root / 'pipeline_key_test.cpp'
        pipeline_test.write_text(pipeline_fixture.replace('/* EXACT_PIPELINE_KEY */',
                                                         'using PipelineWalkState = DrawState;\n' + source[begin:end]))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-I', str(root), str(pipeline_test), '-o', str(root / 'pipeline_key_test')], check=True)
        for normalize in ('0', '1'):
            pipeline_env = dict(os.environ, KARTRECOMP_NATIVE_DEPTH_KEY=normalize)
            subprocess.run([str(root / 'pipeline_key_test')], env=pipeline_env, check=True)
        begin = source.index('struct FrameCommand {')
        end = source.index('\n};', begin) + len('\n};')
        reserve_begin = source.index('static void ReserveFrameCommands(')
        reserve_end = source.index('\n}', reserve_begin) + len('\n}')
        assert 'ReserveFrameCommands(building.commands, commands.size());' in source
        command_fixture = (ROOT / 'tests/frame_command_reserve_fixture.cpp').read_text()
        command_test = root / 'frame_command_reserve_test.cpp'
        command_test.write_text(command_fixture.replace('/* EXACT_FRAME_COMMAND */', source[begin:end])
                                .replace('/* EXACT_RESERVE */', source[reserve_begin:reserve_end]))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(command_test), '-o', str(root / 'frame_command_reserve_test')], check=True)
        subprocess.run([str(root / 'frame_command_reserve_test')], check=True)
        begin = source.index('if (c->op == Op::UpdateUniformBuffer && c->address) {')
        end = source.index('} else if (c->op == Op::CopyBufferToTexture', begin)
        uniform_fixture = (ROOT / 'tests/uniform_submit_fixture.cpp').read_text()
        uniform_test = root / 'uniform_submit_test.cpp'
        uniform_test.write_text(uniform_fixture.replace('/* EXACT_UNIFORM_SUBMIT */',
                                                        source[begin:end] + '}'))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-I', str(root), str(uniform_test), '-o', str(root / 'uniform_submit_test')], check=True)
        subprocess.run([str(root / 'uniform_submit_test')], check=True)
        begin = source.index('constexpr u32 kTextureHandleBase')
        end = source.index('\n}', source.index('constexpr u32 TextureSlot', begin)) + 2
        member = next(line.strip() for line in source.splitlines() if 'texture_queries{};' in line)
        check = source.index('        for (size_t stage = 0; stage < e.texture_queries.size();')
        check_end = source.index('        return true;', check) + len('        return true;')
        capture = source.index('        const Core::NvnHost::CbufQuery cbuf = [&textures, &queries')
        capture_end = source.index('\n        };', capture) + len('\n        };')
        query_fixture = (ROOT / 'tests/texture_query_fixture.cpp').read_text()
        query_test = root / 'texture_query_test.cpp'
        query_test.write_text(query_fixture.replace('/* EXACT_TEXTURE_SLOT */', source[begin:end])
                              .replace('/* EXACT_TEXTURE_QUERY_MEMBER */', member)
                              .replace('/* EXACT_QUERY_CHECK */', source[check:check_end])
                              .replace('/* EXACT_QUERY_CAPTURE */', source[capture:capture_end]))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(query_test), '-o', str(root / 'texture_query_test')], check=True)
        subprocess.run([str(root / 'texture_query_test')], check=True)
        begin = source.index('        constexpr size_t inline_count = 6;')
        end = source.index('        VkPipelineVertexInputStateCreateInfo vis', begin)
        use = source.index('        gpci.stageCount = static_cast<u32>(stage_count);', end)
        use_end = source.index('        gpci.pVertexInputState', use)
        pipeline_stages_fixture = (ROOT / 'tests/pipeline_stages_fixture.cpp').read_text()
        pipeline_stages_test = root / 'pipeline_stages_test.cpp'
        pipeline_stages_test.write_text(pipeline_stages_fixture.replace('/* EXACT_PIPELINE_STAGE_BUILD */', source[begin:end])
                                       .replace('/* EXACT_PIPELINE_STAGE_USE */', source[use:use_end]))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-Wno-missing-field-initializers', str(pipeline_stages_test),
                        '-o', str(root / 'pipeline_stages_test')], check=True)
        subprocess.run([str(root / 'pipeline_stages_test')], check=True)
        begin = source.index('struct SampledViewCache {')
        end = source.index('\n};', source.index('struct RetiredTexture {', begin)) + len('\n};')
        retire = source.index('    void RetireTexture(')
        retire_end = source.index('\n    }', retire) + len('\n    }')
        destroy = source.index('    void DestroyRetired(')
        destroy_end = source.index('\n    }', destroy) + len('\n    }')
        replace = source.rindex('                if (fresh.ok) {', 0, source.index('it->second = std::move(fresh)'))
        replace_end = source.index('\n                }', replace) + len('\n                }')
        assert source.count('RetireTexture(std::move(it->second));') == 2
        assert source.count('sampled.emplace(key, std::move(tex))') == 2
        retire_fixture = (ROOT / 'tests/texture_retirement_fixture.cpp').read_text()
        retire_test = root / 'texture_retirement_test.cpp'
        view_choice_begin = source.index('        auto slot = SampledViewCache::k2D;')
        view_choice_end = source.index('\n    }', view_choice_begin)
        retire_test.write_text(retire_fixture.replace('/* EXACT_SAMPLED_TEXTURE */', source[begin:end])
                               .replace('/* EXACT_VIEW_CHOICE */', source[view_choice_begin:view_choice_end])
                               .replace('/* EXACT_RETIRE_TEXTURE */', source[retire:retire_end])
                               .replace('/* EXACT_DESTROY_RETIRED */', source[destroy:destroy_end])
                               .replace('/* EXACT_REPLACE_TEXTURE */', source[replace:replace_end]))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(retire_test), '-o', str(root / 'texture_retirement_test')], check=True)
        subprocess.run([str(root / 'texture_retirement_test')], check=True)
        def exact_block(start, end):
            lo = source.index(start)
            return source[lo:source.index(end, lo) + len(end)]

        recreation_fixture = (ROOT / 'tests/image_recreation_fixture.cpp').read_text()
        recreation_test = root / 'image_recreation_test.cpp'
        recreation_test.write_text(recreation_fixture.replace('/* EXACT_RECREATION_TYPES */', '\n'.join(
            exact_block('struct ' + name + ' {', '\n};') for name in ('FormatInfo', 'Image', 'SampledViewCache', 'RetiredTexture')))
            .replace('/* EXACT_PENDING_INIT */', '\n'.join(exact_block('    ' + sig + '(', '\n    }')
                for sig in ('void QueueImageInit', 'bool NeedsImageInit', 'void ForgetImageInit')))
            .replace('/* EXACT_RECREATION_FUNCTIONS */', '\n'.join(exact_block('    void ' + name + '(', '\n    }')
                for name in ('ResizeImageScale', 'GrowImageLevels', 'GrowImageLayers', 'TextureCopyRetire'))))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(recreation_test), '-o', str(root / 'image_recreation_test')], check=True)
        subprocess.run([str(root / 'image_recreation_test')], check=True)
        attachment_fixture = (ROOT / 'tests/render_attachment_prefix_fixture.cpp').read_text()
        attachment_test = root / 'render_attachment_prefix_test.cpp'
        attachment_test.write_text(attachment_fixture.replace('/* EXACT_BEGIN_RENDERING */',
                                                               exact_block('    bool BeginRendering(', '\n    }'))
                                   .replace('/* EXACT_END_RENDERING */', exact_block('    void EndRendering(', '\n    }')))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-Wno-missing-field-initializers', str(attachment_test), '-o',
                        str(root / 'render_attachment_prefix_test')], check=True)
        subprocess.run([str(root / 'render_attachment_prefix_test')], check=True)
        image_lookup_fixture = (ROOT / 'tests/sample_image_lookup_fixture.cpp').read_text()
        image_lookup = root / 'sample_image_lookup.cpp'
        image_lookup.write_text(image_lookup_fixture.replace('/* EXACT_SAMPLE_IMAGE_LOOKUP */', '\n'.join(
            exact_block('    ' + sig + '(', '\n    }') for sig in (
                'Image* FindImageAlias', 'static bool HasImageStorage', 'Image* ScanImageStorage',
                'Image* FindImageByStorage', 'Image* FindSampleImage'))))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra', '-Werror',
                        str(image_lookup), '-o', str(root / 'sample_image_lookup')], check=True)
        subprocess.run([str(root / 'sample_image_lookup')], check=True)
        allocated_key_fixture = (ROOT / 'tests/allocated_descriptor_key_fixture.cpp').read_text()
        allocated_key = root / 'allocated_descriptor_key.cpp'
        allocated_key.write_text(allocated_key_fixture.replace('/* EXACT_ALLOCATED_DESCRIPTOR_KEY */',
                                                                  exact_block('    static void BuildAllocatedDescriptorKey(', '\n    }')))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra', '-Werror',
                        str(allocated_key), '-o', str(root / 'allocated_descriptor_key')], check=True)
        subprocess.run([str(root / 'allocated_descriptor_key')], check=True)
        assert source.count('LowSpec::RunJobs(') == 5
        assert 'TextureIdSet seen_ids;' in source
        assert 'PrefetchTextureKeySet& keys)' in source
        assert '!keys.Insert(key)' in source
        queue = exact_block('    bool PrebuildPipelines(', '\n    }')
        assert 'decltype(pipelines) queued;' in queue
        assert queue.index('LowSpec::RunJobs(jobs.size()') < queue.index('pipelines.merge(queued);')
        queue_types = queue[queue.index('        struct Job {'):queue.index('        PipelineWalkState st = persistent_state;')]
        queue_types = queue_types.replace('        std::vector<u64> program_key;\n', '')
        discover = queue.index('                if (pipelines.contains(key)')
        discover_end = queue.index('\n                continue;\n', discover) + 1
        worker = queue.index('            const Job& j = jobs[i];')
        worker_end = queue.index('        });', worker)
        finish_walk = queue.index('        if (jobs.size() < 2)')
        finish_walk_end = queue.index('        const u32 count', finish_walk)
        publication = queue.index('        for (const Job& job : jobs)')
        publication_end = queue.index('        return true;', publication)
        queue_fixture = (ROOT / 'tests/pipeline_queue_fixture.cpp').read_text()
        queue_test = root / 'pipeline_queue_test.cpp'
        arena = exact_block('    template <class T>\n    class PipelineVertexArena', '\n    };')
        queue_test.write_text(queue_fixture.replace('/* EXACT_ARENA */', arena)
                              .replace('/* EXACT_QUEUE_TYPES */', queue_types)
                              .replace('/* EXACT_QUEUE_DISCOVERY */',
                                       queue[discover:discover_end].replace(' break;', ' continue;'))
                              .replace('/* EXACT_FINISH_WALK */', queue[finish_walk:finish_walk_end].replace(
                                  'return serial_miss', 'pipelines.swap(live); return serial_miss'))
                              .replace('/* EXACT_QUEUE_WORKER */', queue[worker:worker_end])
                              .replace('/* EXACT_QUEUE_PUBLICATION */', queue[publication:publication_end]))
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-pthread', str(queue_test), '-o', str(root / 'pipeline_queue_test')], check=True)
        subprocess.run([str(root / 'pipeline_queue_test')], check=True)
        walk_fixture = (ROOT / 'tests/pipeline_prebuild_walk_fixture.cpp').read_text()
        walk_test = root / 'pipeline_prebuild_walk.cpp'
        walk_test.write_text(walk_fixture.replace('/* EXACT_PROGRAM_LOOKUP_KEY */', uint_source[key_begin:uint_begin])
                            .replace('/* EXACT_WALK */', arena + ';\n' + queue))
        walk_exe = root / 'pipeline_prebuild_walk'
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', str(walk_test), '-o', str(walk_exe)], check=True)
        walk_env = dict(os.environ)
        walk_env.pop('KARTRECOMP_NATIVE_NOPARALLEL', None)
        subprocess.run([str(walk_exe)], env=walk_env, check=True)
        subprocess.run([str(walk_exe)], env=dict(walk_env, KARTRECOMP_NATIVE_NOPARALLEL='1'), check=True)
        test = root / 'test.cpp'
        test.write_text(r'''
#include "src/suyu_cmd/native_gpu/low_spec_parallel.h"
#include <array>
#include <cassert>
#include <mutex>
#include <set>

int main() {
    using namespace KartRecomp::LowSpec;
    for (unsigned available = 0; available <= 128; ++available)
        for (std::size_t requested = 0; requested <= 32; ++requested)
            for (std::size_t jobs = 0; jobs <= 32; ++jobs) {
                auto budget = std::max(1u, available);
                if (budget <= 8) budget = std::max(1u, budget / 2);
                assert(WorkerCount(jobs, requested, available, true) ==
                    std::min({jobs, std::max<std::size_t>(1, requested), std::size_t(budget)}));
                assert(WorkerCount(jobs, requested, available, false) ==
                    std::min(jobs, std::max<std::size_t>(1, requested)));
            }
    assert(AvailableCpus() >= 1);
    const auto caller = std::this_thread::get_id();
    RunJobs(0, 4, [](std::size_t) { assert(false); });
    for (std::size_t limit : {0, 1, 2, 4, 16}) {
        for (int repeat = 0; repeat < 20; ++repeat) {
            std::array<std::atomic<unsigned>, 257> seen{};
            std::set<std::thread::id> participants;
            std::mutex m;
            RunJobs(seen.size(), limit, [&](std::size_t i) {
                ++seen[i];
                std::scoped_lock lock{m};
                participants.insert(std::this_thread::get_id());
            });
            for (const auto& n : seen) assert(n == 1);
            assert(participants.size() <= std::max<std::size_t>(1, limit));
            if (limit <= 1) assert(participants.count(caller) == 1);
        }
    }
#if defined(__linux__)
    cpu_set_t old_mask, small;
    if (sched_getaffinity(0, sizeof(old_mask), &old_mask) == 0) {
        CPU_ZERO(&small);
        for (int i = 0; i < CPU_SETSIZE; ++i) {
            if (CPU_ISSET(i, &old_mask)) { CPU_SET(i, &small); break; }
        }
        if (sched_setaffinity(0, sizeof(small), &small) == 0) {
            assert(AvailableCpus() == 1);
            if (AffinityBudgetEnabled())
                RunJobs(257, 16, [&](std::size_t) { assert(std::this_thread::get_id() == caller); });
            assert(sched_setaffinity(0, sizeof(old_mask), &old_mask) == 0);
        }
    }
#endif
    // A single job must execute on the caller even at a high worker limit.
    RunJobs(1, 16, [&](std::size_t i) {
        assert(i == 0 && std::this_thread::get_id() == caller);
    });
}
''')
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-pthread', str(test), '-o', str(root / 'test')], check=True)
        subprocess.run([str(root / 'test')], check=True)
    print('Renderer patch application and worker helper PASS (not a full Vulkan build)')


if __name__ == '__main__':
    main()
