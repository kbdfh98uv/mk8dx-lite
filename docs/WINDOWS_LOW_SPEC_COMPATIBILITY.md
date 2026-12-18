# Windows low-spec bring-up

The first candidate targets Windows 10 and 11 on x86-64. This is a test target, not a claim about playability or minimum hardware. Keep Linux and the native renderer optimizations enabled. Windows 7, Windows 8 and Windows 8.1 are separate legacy investigations; neither the modern Qt launcher nor this engine package is validated on any of them.

## Evidence and candidate

- Windows engine, launcher and package assembly passed in [run 47738699618](https://github.com/kbdfh98uv/mk8dx-lite/actions/runs/47738699618) at `90a850c`. It is an older baseline, not proof that this candidate runs on old hardware or a particular Windows version.
- The initial candidate combined Dot renderer `9a8592a` and runtime `2bb4413`. Verify the exact checkout SHA for later candidates; Linux renderer and portable-tool tests do not substitute for a native Windows build or race.
- The existing [Windows workflow](../.github/workflows/phase7-windows-engine.yml) builds the engine and exporter and checks native module loading. Run it for the candidate before treating any Windows package as available. Then validate the launcher and bundle on a clean x64 installation. Success on a hosted runner is not success on Windows 10, Windows 11, or a legacy release.

## Low-end checks

1. Record exact Windows version and build, x64 architecture, RAM, CPU, GPU model and driver. The presence of `vulkan-1.dll` alone does not prove that the GPU driver exposes the needed Vulkan features.
2. Check the portable bundle and synthetic startup on Windows 10 and 11 separately. Keep optional upscaling and frame-generation plugins off during the baseline.
3. On a representative low-end PC, measure the same race segment with unchanged settings. Record working set and private bytes separately, GPU memory where the driver reports it, and frame times including p95/p99. An Intel N100 with 4 GB is one reference, not the minimum requirement. Do not substitute these Windows memory counters for Linux PSS.
   Follow the [Windows capture and comparison steps](WINDOWS_LOW_SPEC_METRICS.md) for matched course-entry and steady-race windows.
4. For 7, 8 and 8.1, first audit the executable and DLL imports, MSVC runtime, launcher and vendor Vulkan driver against each exact OS version. Keep any legacy experiment separate from the modern package. Do not declare support based on a launcher opening, a loader DLL existing, a VM without GPU acceleration, or an older build passing CI. Do not recommend these unsupported Windows releases for connected use.

The fork's [Windows README](https://github.com/kbdfh98uv/mk8dx-lite/blob/ded666a1cc23b0b8c5ad434aa5c73fe8dacdb335/README.md) describes the existing Windows 10/11 x64 and Qt 6.7 setup. Microsoft's [current v14 Redistributable guidance](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist/) lists Windows 10 and 11. This alone does not decide what a separate, older toolchain could run.

### Source audit: optional labels versus essential memory mapping

Thread names now resolve the optional [SetThreadDescription API](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-setthreaddescription) at runtime. If neither system DLL exposes it, the engine skips only the diagnostic label. The host tests use a mocked Windows loader and do not establish that the resulting executable loads on Windows.

The backing section now uses [CreateFileMappingW](https://learn.microsoft.com/en-us/windows/win32/api/memoryapi/nf-memoryapi-createfilemappingw) instead of requiring [CreateFileMapping2](https://learn.microsoft.com/en-us/windows/win32/api/memoryapi/nf-memoryapi-createfilemapping2), whose documentation lists build 20348. The section remains unnamed, paging-file-backed and committed with read/write protection; the existing view placement and protections do not change. The host test covers size splitting above and below 4 GiB and preserves failure handling.

This does not remove the Windows memory backend's dependence on modern address-space placeholders: it still requires `VirtualAlloc2`, `MapViewOfFile3` and `UnmapViewOfFile2`. Missing APIs now produce a compatibility error that names the absent export, rather than a generic allocation exception. Microsoft documents [MapViewOfFile3](https://learn.microsoft.com/es-es/windows/win32/api/memoryapi/nf-memoryapi-mapviewoffile3) for Windows 10 version 1803 or later. Treat that as a necessary floor, not a validated minimum for the full package. Windows 7/8/8.1 still need a separately tested memory backend.
