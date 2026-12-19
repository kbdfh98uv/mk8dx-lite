#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Run an original clear/submit/present fixture with an already built Linux Ninja engine.

Usage: test_linux_headless_present.py BUILD_DIR
Requires compile_commands.json. By default the Vulkan driver must support
VK_EXT_headless_surface; Wayland mode instead needs a live Wayland socket.
With Mesa software Vulkan set VK_DRIVER_FILES to the Lavapipe ICD manifest.
The fixture relinks in a temp directory; it does not modify the engine binary.
No title assets are used. The default does not open a window.
Set DOT_TEST_WAYLAND=1 from an active Wayland session to use the production
SDL/Vulkan window and verify eight presented images without X11 fallback.
That mode does not run the headless dispatch-table instrumentation options.
Set DOT_TEST_PRESENT_REPORT to a new JSON file to retain verified image
checksums and binary provenance. The report is not a gameplay benchmark.
Set DOT_TEST_FSR_FLIGHT=1 to use FSR1 and require eight allocations and six
resets across two fenced flight pools. The default path requires zero of both.
Set DOT_TEST_INDEX_BINDING=1 to exercise the production index-binding wrapper
on the real test driver; 64 requests must yield 32 calls across eight presents.
This records binds but does not submit an indexed draw.
Set DOT_TEST_PASS_PUSH=1 to check complete pass-dependent payloads at the
Vulkan driver boundary (no game shader or race).
Set DOT_TEST_PUSH_CONSTANTS=1 to check byte changes, partial writes, and
recording resets: eight frames each emit exactly five all-graphics writes.
The probe does not issue draws using the test layout.
Set DOT_TEST_VERTEX_BINDING=1 to verify matching prefixes, offset changes and
recording resets against the software driver. No draw uses these vertex binds.
Set DOT_TEST_DRAW_SCISSOR=1 to check scaled rectangles sent through the
production memo and dynamic state to the driver. The probe records commands
but does not issue a draw using these rectangles.
DOT_TEST_ALLOCATED_SET=0/1 exercises the actual allocated-set lookup and Vulkan
UBO update per frame with the last-key memo off/on, without a shader draw.
The deferral guard must also skip 16 synthetic UBO requests per frame.
Set DOT_TEST_PREFETCH_KEYS=1 to verify bounded texture-key scratch reuse in
an instrumented renderer during software Vulkan presentation. Inputs are
synthetic and do not exercise any game textures or race.
"""
import csv
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def add_allocated_set_probe(source):
    """Run the production lookup/allocation block with an ordinary Vulkan UBO."""
    start = source.index("            std::string& key = draw_descriptor_key;")
    stop = source.index("\n        }", start)
    block = source[start:stop]
    guard_start = source.rindex("        if (hit_deferred) {", 0, start)
    guard_end = source.index("\n        if (!prog->push) {", guard_start)
    guard = source[guard_start:guard_end]
    assert "++skip_deferred" in guard and "return false" in guard
    assert "allocated_descriptor_memo.Find" in block and "AllocateFlightDescriptors" in block
    counter = "        const AllocatedDescriptorCache::value_type* last = nullptr;"
    hit = "            if (last && last->first == key) return last->second;"
    member = "    AllocatedDescriptorMemo allocated_descriptor_memo;"
    destroy = "        vk.vkDestroyDevice(device, nullptr);"
    for anchor in (counter, hit, member, destroy):
        assert source.count(anchor) == 1, anchor
    source = source.replace(counter, counter + "\n        u32 fixture_fast_hits = 0;")
    source = source.replace(hit, "            if (last && last->first == key) { ++fixture_fast_hits; return last->second; }")
    source = source.replace(member, member + "\n    VkDescriptorSetLayout fixture_allocated_layout = VK_NULL_HANDLE;")
    source = source.replace(destroy,
        "        if (fixture_allocated_layout) vk.vkDestroyDescriptorSetLayout(device, fixture_allocated_layout, nullptr);\n" + destroy)
    return source, """
        if (!fixture_allocated_layout) {
            const VkDescriptorSetLayoutBinding binding{0, VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, 1,
                                                       VK_SHADER_STAGE_VERTEX_BIT, nullptr};
            VkDescriptorSetLayoutCreateInfo info{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
            info.bindingCount = 1;
            info.pBindings = &binding;
            if (vk.vkCreateDescriptorSetLayout(device, &info, nullptr, &fixture_allocated_layout) != VK_SUCCESS)
                std::abort();
        }
        {
            if (!descriptor_cache.empty() || allocated_descriptor_memo.last) std::abort();
            const struct { VkDescriptorSetLayout set_layout; } fixture_program{fixture_allocated_layout};
            const auto* prog = &fixture_program;
            const u32 before = allocated_descriptor_memo.fixture_fast_hits;
            const u64 regular_hits = descriptor_cache_hits;
            u32 skip_deferred = 0;
            auto resolve = [&](VkDeviceSize offset, VkDescriptorSet& set, bool hit_deferred = false) {
                const VkDescriptorBufferInfo buffer{ring, offset, 16};
                std::vector<VkWriteDescriptorSet> writes(1);
                auto& write = writes.front();
                write.sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET;
                write.descriptorCount = 1;
                write.descriptorType = VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER;
                write.pBufferInfo = &buffer;
""" + guard + "\n" + block + """
                return true;
            };
            const VkDeviceSize second = ubo_align;
            for (u32 i = 0; i < 16; ++i) {
                VkDescriptorSet deferred = VK_NULL_HANDLE;
                if (resolve(i * second, deferred, true) || deferred) std::abort();
            }
            if (skip_deferred != 16 || !descriptor_cache.empty() || allocated_descriptor_memo.last ||
                descriptor_cache_hits != regular_hits) std::abort();
            const VkDeviceSize offsets[]{0, 0, second, second, 0, 0};
            VkDescriptorSet sets[6]{};
            for (u32 i = 0; i < 6; ++i)
                if (!resolve(offsets[i], sets[i]) || !sets[i]) std::abort();
            const char* memo = std::getenv("KARTRECOMP_NATIVE_ALLOCATED_SET_MEMO");
            const u32 expected_fast_hits = memo && std::string_view{memo} == "1" ? 3 : 0;
            if (sets[0] != sets[1] || sets[0] != sets[4] || sets[0] != sets[5] ||
                sets[2] != sets[3] || sets[0] == sets[2] || descriptor_cache.size() != 2 ||
                descriptor_cache_hits - regular_hits != 4 ||
                allocated_descriptor_memo.fixture_fast_hits - before != expected_fast_hits) std::abort();
        }
"""


def require_wayland_socket(env):
    """Check the explicit Unix socket before spending time building the fixture."""
    display = Path(env.get("WAYLAND_DISPLAY") or "wayland-0")
    if not display.is_absolute():
        runtime = env.get("XDG_RUNTIME_DIR")
        if not runtime or not Path(runtime).is_absolute():
            raise ValueError("Wayland unavailable: set XDG_RUNTIME_DIR or use an absolute WAYLAND_DISPLAY")
        display = Path(runtime) / display
    try:
        mode = display.stat().st_mode
    except OSError as exc:
        raise ValueError(f"Wayland unavailable: cannot stat the display socket ({exc.strerror})") from exc
    if not stat.S_ISSOCK(mode):
        raise ValueError("Wayland unavailable: the selected display is not a Unix socket")
    return display


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main(build):
    build = build.resolve()
    wayland = os.environ.get("DOT_TEST_WAYLAND") == "1"
    if wayland and any(os.environ.get(f"DOT_TEST_{probe}") for probe in (
            "FSR_FLIGHT", "INDEX_BINDING", "PUSH_CONSTANTS", "PASS_PUSH", "VERTEX_BINDING",
            "DRAW_SCISSOR", "ALLOCATED_SET", "PREFETCH_KEYS")):
        raise ValueError("the Wayland window test cannot be combined with headless probes")
    endpoint = require_wayland_socket(os.environ) if wayland else None
    report = os.environ.get("DOT_TEST_PRESENT_REPORT")
    commands = json.loads((build / "compile_commands.json").read_text())
    recipe = next(c for c in commands if c["file"].endswith("/suyu_cmd/suyu.cpp")
                  and "mk8d-engine.dir" in c["command"])
    src = Path(recipe["file"])
    source = src.read_text()
    marker = "    Common::Log::Start();\n"
    assert source.count(marker) == 1, "unexpected engine entrypoint"
    match = re.search(r'-DKARTRECOMP_ENGINE_VERSION=\\?"([^"\\]+)', recipe["command"])
    assert match, "engine version missing from compile command"
    with tempfile.TemporaryDirectory(prefix="mk8dx-headless-") as tmp:
        tmp = Path(tmp)
        probe = tmp / "suyu-probe.cpp"
        include = "#include <SDL3/SDL_video.h>\n"
        assert source.count(include) == 1, "unexpected SDL includes"
        source = source.replace(include, include + "#include <SDL3/SDL_init.h>\n", 1)
        probe.write_text(source.replace(marker, marker + (HERE / "native_headless_present.inc").read_text(), 1))
        cmd = shlex.split(recipe["command"])
        index = cmd.index("-o") + 1
        previous, obj = cmd[index], tmp / "suyu-probe.o"
        cmd[index] = str(obj)
        cmd[cmd.index(str(src))] = str(probe)
        cmd[1:1] = ["-iquote", str(src.parent)]
        subprocess.run(cmd, cwd=recipe["directory"], check=True, timeout=180)
        replacement = None
        index_probe = os.environ.get("DOT_TEST_INDEX_BINDING")
        pass_push_probe = os.environ.get("DOT_TEST_PASS_PUSH")
        push_probe = os.environ.get("DOT_TEST_PUSH_CONSTANTS") or pass_push_probe
        vertex_probe = os.environ.get("DOT_TEST_VERTEX_BINDING")
        scissor_probe = os.environ.get("DOT_TEST_DRAW_SCISSOR")
        allocated_probe = os.environ.get("DOT_TEST_ALLOCATED_SET")
        if allocated_probe not in (None, "0", "1"):
            raise ValueError("DOT_TEST_ALLOCATED_SET must be 0 or 1")
        prefetch_probe = os.environ.get("DOT_TEST_PREFETCH_KEYS") == "1"
        if (index_probe or push_probe or vertex_probe or scissor_probe or
                allocated_probe is not None or prefetch_probe):
            renderer = next(c for c in commands if c["file"].endswith("/native_gpu/vk_shadow_backend.cpp")
                            and "mk8d-engine.dir" in c["command"])
            original = Path(renderer["file"])
            render_source = original.read_text()
            marker = "        CollectGpuTiming(); // this slot's last frame (done): before its queries are reset"
            assert render_source.count(marker) == 1
            commands_probe = ""
            if allocated_probe is not None:
                render_source, commands_probe = add_allocated_set_probe(render_source)
            if prefetch_probe:
                assert "class PrefetchTextureKeySet" in render_source, "0164 renderer patch is required"
                render_source = "#include <cstdio>\n" + render_source
                commands_probe += """
        {
            static bool checked = false;
            if (!checked) {
                std::optional<PrefetchDenseKeys> scratch;
                auto populate = [&](size_t count) {
                    PrefetchTextureKeySet keys{scratch};
                    for (size_t pass = 0; pass < 3; ++pass) {
                        for (size_t i = 0; i < count; ++i) {
                            const u64 key = (static_cast<u64>(i) << 32) | 17;
                            if (keys.Insert(key) != (pass == 0)) std::abort();
                        }
                    }
                };
                populate(600);
                if (!scratch || !scratch->empty()) std::abort();
                const auto buckets = scratch->bucket_count();
                if (buckets == 0 || buckets > 2048) std::abort();
                for (int i = 0; i < 3; ++i) {
                    populate(600);
                    if (!scratch || !scratch->empty() ||
                        scratch->bucket_count() != buckets) std::abort();
                }
                populate(4);
                if (scratch) std::abort();
                populate(5000);
                if (scratch) std::abort();
                populate(600);
                if (!scratch || !scratch->empty() ||
                    scratch->bucket_count() != buckets) std::abort();
                std::fputs("PASS prefetch key scratch\\n", stderr);
                checked = true;
            }
        }
"""
            if index_probe:
                assert "void BindDrawIndexBuffer(" in render_source
                commands_probe += ("        BindDrawIndexBuffer(ring, 0, VK_INDEX_TYPE_UINT16);\n" * 2
                                   + "        BindDrawIndexBuffer(ring, 32, VK_INDEX_TYPE_UINT16);\n" * 2
                                   + "        BindDrawIndexBuffer(ring, 32, VK_INDEX_TYPE_UINT32);\n" * 2
                                   + "        BindDrawIndexBuffer(ring, 0, VK_INDEX_TYPE_UINT16);\n" * 2)
            if vertex_probe:
                assert "void BindDrawVertexBuffers(" in render_source
                commands_probe += """
        {
            const VkBuffer buffers[]{ring, ring};
            constexpr VkDeviceSize full[]{184, 192};
            constexpr VkDeviceSize changed[]{184, 200};
            BindDrawVertexBuffers(2, buffers, full);
            BindDrawVertexBuffers(2, buffers, full);
            BindDrawVertexBuffers(1, buffers, full);
            BindDrawVertexBuffers(2, buffers, changed);
            BindDrawVertexBuffers(1, buffers, full);
            BindDrawVertexBuffers(2, buffers, changed);
            BindDrawVertexBuffers(2, buffers, full);
        }
"""
            if scissor_probe:
                assert "scissor_memo.Reuse(st.scissor" in render_source
                commands_probe += """
        {
            constexpr s32 base[]{18, 20, 848, 480};
            constexpr s32 narrow[]{18, 20, 816, 480};
            auto emit = [&](const s32* rect, float x) {
                const auto sc = scissor_memo.Reuse(rect, .5f, .625f, x);
                if (draw_dynamic.Scissor(sc)) vk.vkCmdSetScissor(cmd, 0, 1, &sc);
            };
            draw_dynamic.valid = 0;
            for (int i = 0; i < 2; ++i) emit(base, 62.0f);
            for (int i = 0; i < 2; ++i) emit(narrow, 62.0f);
            for (int i = 0; i < 2; ++i) emit(base, 63.0f);
            for (int i = 0; i < 2; ++i) emit(base, 62.0f);
            draw_dynamic.valid = 0;
        }
"""
            if push_probe:
                assert "void PushDrawConstants(" in render_source
                create = "    DrawPushState draw_push_state;"
                destroy = "        vk.vkDestroyDevice(device, nullptr);"
                assert render_source.count(create) == render_source.count(destroy) == 1
                render_source = render_source.replace(create, create +
                    "\n    VkPipelineLayout fixture_push_layout = VK_NULL_HANDLE;")
                render_source = render_source.replace(destroy,
                    "        if (fixture_push_layout) vk.vkDestroyPipelineLayout(device, fixture_push_layout, nullptr);\n" +
                    destroy)
                commands_probe += """
        if (!fixture_push_layout) {
            const VkPushConstantRange range{VK_SHADER_STAGE_ALL_GRAPHICS,0,kPushSize};
            VkPipelineLayoutCreateInfo info{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
            info.pushConstantRangeCount=1;
            info.pPushConstantRanges=&range;
            if (vk.vkCreatePipelineLayout(device,&info,nullptr,&fixture_push_layout)!=VK_SUCCESS) std::abort();
        }
"""
                if pass_push_probe:
                    assert "DrawPassPush draw_pass_push;" in render_source
                    commands_probe += """
        {
            DrawPassPush::TextureBits bits{};
            draw_pass_push.Prepare(2.0f, 854, 480);
            auto emit = [&] {
                PushDrawConstants(fixture_push_layout, draw_pass_push.ForDraw(bits));
            };
            emit();
            emit();
            bits[0] = 1;
            bits[3] = 0xa5;
            emit();
            emit();
            const std::array<u8, 4> partial{7, 0, 0, 0};
            WriteOtherPushConstants(fixture_push_layout, VK_SHADER_STAGE_ALL_GRAPHICS, 0, 4,
                                    partial.data());
            emit();
            emit();
            draw_pass_push.Prepare(0.5f, 640, 360);
            // Keep texture words fixed: changing the pass alone must trigger a write.
            emit();
            emit();
        }
"""
                else:
                    commands_probe += """
        {
            DrawPushState::Payload value{};
            PushDrawConstants(fixture_push_layout,value);
            PushDrawConstants(fixture_push_layout,value);
            value[0]=1;
            PushDrawConstants(fixture_push_layout,value);
            PushDrawConstants(fixture_push_layout,value);
            const std::array<u8,4> partial{7,0,0,0};
            WriteOtherPushConstants(fixture_push_layout,VK_SHADER_STAGE_ALL_GRAPHICS,0,4,partial.data());
            PushDrawConstants(fixture_push_layout,value);
            PushDrawConstants(fixture_push_layout,value);
            value[0]=0;
            PushDrawConstants(fixture_push_layout,value);
        }
"""
            source_probe = tmp / "renderer-probe.cpp"
            source_probe.write_text(render_source.replace(marker, commands_probe + marker, 1))
            render_cmd = shlex.split(renderer["command"])
            render_out = render_cmd.index("-o") + 1
            replacement = render_cmd[render_out], str(tmp / "renderer-probe.o")
            render_cmd[render_out] = replacement[1]
            render_cmd[render_cmd.index(str(original))] = str(source_probe)
            render_cmd[1:1] = ["-iquote", str(original.parent)]
            subprocess.run(render_cmd, cwd=renderer["directory"], check=True, timeout=180)
        # Use only the already-built target's linker inputs, replacing its main
        # object and output. Ninja's post-link action is not reused.
        cache = (build / "CMakeCache.txt").read_text()
        ninja = re.search(r"^CMAKE_MAKE_PROGRAM:FILEPATH=(.+)$", cache, re.M)
        run = subprocess.check_output([ninja[1] if ninja else "ninja", "-t", "commands", "mk8d-engine"],
                                      cwd=build, text=True)
        line = run.splitlines()[-1]
        steps = line.split(" && ")
        link = next(shlex.split(s) for s in steps if " -o bin/mk8d-engine " in s)
        exe = tmp / "mk8d-headless-probe"
        link[link.index(previous)] = str(obj)
        if replacement:
            link[link.index(replacement[0])] = replacement[1]
        link[link.index("-o") + 1] = str(exe)
        subprocess.run(link, cwd=build, check=True, timeout=180)
        modules = tmp / "modules"
        modules.mkdir()
        subprocess.run([os.environ.get("CC", "cc"), "-std=c11", "-shared", "-fPIC", "-fvisibility=hidden",
                        str(HERE / "native_preflight_fixture.c"), "-o",
                        str(modules / "recompiled_image.so")], check=True, timeout=30)
        (modules / "module.json").write_text(json.dumps(
            {"engineVersion": match[1], "update": "4.0.1", "modules": ["image"]}))
        for name in ("home", "data", "config", "cache", "runtime"):
            (tmp / name).mkdir(mode=0o700)
        present = tmp / "present.csv"
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("KARTRECOMP_", "SUYU_")) and k not in ("DISPLAY", "WAYLAND_DISPLAY", "WAYLAND_SOCKET")}
        env.update(HOME=str(tmp / "home"), XDG_DATA_HOME=str(tmp / "data"), XDG_CONFIG_HOME=str(tmp / "config"),
                   XDG_CACHE_HOME=str(tmp / "cache"), XDG_RUNTIME_DIR=str(tmp / "runtime"),
                   DOT_HEADLESS_PRESENT_FIXTURE="1", KARTRECOMP_NATIVE_GPU="shadow",
                   KARTRECOMP_LOW_SPEC_PRESENT_CSV=str(present), KARTRECOMP_NATIVE_READONLY_REUSE="1",
                   KARTRECOMP_OVERLAY_SHOTS="1", KARTRECOMP_NATIVE_SHOTS="1")
        if allocated_probe is not None:
            env["KARTRECOMP_NATIVE_ALLOCATED_SET_MEMO"] = allocated_probe
        if os.environ.get("DOT_TEST_FSR_FLIGHT"):
            env.update(KARTRECOMP_UPSCALER="fsr1", KARTRECOMP_LOW_SPEC="1",
                       KARTRECOMP_NATIVE_FSR_FLIGHT_SETS="1")
        if wayland:
            # Inherit only the intended Wayland endpoint; DISPLAY was removed
            # above and the fixture additionally checks SDL's actual driver.
            env.pop("SDL_VIDEODRIVER", None)
            env["SDL_VIDEO_DRIVER"] = "wayland"
            env["WAYLAND_DISPLAY"] = str(endpoint)
            runtime = os.environ.get("XDG_RUNTIME_DIR")
            if runtime and Path(runtime).is_absolute():
                env["XDG_RUNTIME_DIR"] = runtime
        result = subprocess.run([str(exe), "--module-dir", str(modules)], cwd=tmp, env=env,
                                stderr=subprocess.PIPE if prefetch_probe else None,
                                text=True, timeout=40)
        if prefetch_probe:
            print(result.stderr, file=sys.stderr, end="")
        result.check_returncode()
        if prefetch_probe:
            assert "PASS prefetch key scratch" in result.stderr.splitlines(), "renderer probe did not run"
        with present.open() as f:
            rows = list(csv.DictReader(f))
        assert [int(r["frame"]) for r in rows] == list(range(1, 8)), "missing or failed present intervals"
        assert all(int(r["ring_overflows"]) == 0 for r in rows)
        stamps = [int(r["monotonic_ns"]) for r in rows]
        assert all(stamp > 0 for stamp in stamps)
        assert all(int(r["pid"]) > 0 and r["pid"] == rows[0]["pid"] for r in rows)
        for start, end, row in zip(stamps, stamps[1:], rows[1:]):
            assert end > start and Decimal(row["interval_ms"]) * 1_000_000 == end - start, row
        frames = sorted(tmp.rglob("shot_*_ov_*.ppm"))
        assert len(frames) == 8, "missing swapchain images"
        images = []
        for frame in frames:
            ppm = frame.read_bytes()
            header, shape, maximum, pixels = ppm.split(b"\n", 3)
            width, height = map(int, shape.split())
            assert header == b"P6" and maximum == b"255" and len(pixels) == width * height * 3
            center = ((height // 2) * width + width // 2) * 3
            red, green, blue = pixels[center:center+3]
            assert green >= 150 and green > max(red, blue) + 70, (frame.name, red, green, blue)
            if report:
                images.append({"width": width, "height": height,
                               "sha256": hashlib.sha256(ppm).hexdigest()})
        kind = "native Wayland" if wayland else "headless"
        if report:
            evidence = {
                "schema_version": 1,
                "fixture": "synthetic_clear_submit_present",
                "presentation": "wayland" if wayland else "headless",
                "engine_version": match[1],
                "engine_sha256": sha256_file(build / "bin" / "mk8d-engine"),
                "probe_sha256": sha256_file(exe),
                "intervals_verified": len(rows),
                "images_verified": images,
            }
            with Path(report).open("x", encoding="utf-8") as f:
                json.dump(evidence, f, indent=2)
                f.write("\n")
        print(f"PASS: eight verified swapchain images and seven consecutive {kind} present intervals")


if __name__ == "__main__":
    try:
        main(Path(sys.argv[1]))
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
