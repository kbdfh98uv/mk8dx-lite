# mk8dx-lite

Experimental low-spec, ahead-of-time (AOT) native recompilation project for Mario Kart 8 Deluxe, forked from Racing 8 DX Recomp. The goal is to make native recompilation accessible to low-end PCs, without a guest interpreter or JIT. The project is not tied to a specific CPU, GPU vendor or RAM capacity.

## Target and status

| | |
|---|---|
| Target hardware | Low-end PCs, including older and resource-constrained systems |
| CPU | Portable x86-64 baseline (SSE2), optional host-supported ISA optimizations |
| Graphics | Compatible Vulkan GPUs, including integrated and entry-level discrete graphics |
| Memory | Minimize RAM and VRAM use; no fixed RAM target or certified minimum yet |
| Acceptance | Normal game speed; 720p or lower output; mean ≥30 native FPS, 1% low ≥24 FPS as a target, not a result |
| Active development | `low-spec-optimization` — phase 11, AArch64 semantics and atomic memory validation |

The fork has two distinct execution paths: the existing static exporter and patched engine, and an experimental independent recompiler/runtime. The latter is not yet a playable release. Prior upstream gameplay claims and isolated microbenchmarks are not proof of performance on low-end PCs. Full engine and retail-title certification remain open.

## Architecture

1. Locally supplied game files are inspected and translated from AArch64 into native host code before execution.
2. The runtime maps the modules, resolves relocations and dispatches only compiled native entries. Missing entries fail explicitly.
3. Native SDK bridges and the NVN-to-Vulkan backend reduce host overhead while preserving game behavior.

The independent pipeline lives in `recompiler/` and `runtime/kart_runtime/`. Production compatibility and integration patches live in `patches/suyu/`. See [engine ownership](docs/ENGINE_OWNERSHIP.md) and [exporter boundary](docs/EXPORTER_OWNERSHIP_BOUNDARY.md).

## Build and use

Build the basic first-party Qt 6 launcher (CMake 3.22+, Ninja, Qt Widgets/Network and Zlib development dependencies):

```sh
cmake -S . -B build -G Ninja
cmake --build build --target mk8dx-lite
./build/app/mk8dx-lite
```

This builds the modern full-feature launcher and setup helper, not a complete standalone game engine. The original `kartrecomp` interface remains available as a separate target. The existing setup workflow accepts a legally obtained base game, supported update (3.0.4 or 4.0.1), keys and firmware supplied by the user. See the [build pipeline](docs/PIPELINE.md) and [low-spec CLI guide](docs/LOW_SPEC_CLI.md). Windows is a secondary platform: [handoff](docs/HANDOFF-WINDOWS.md).

See [basic launcher](docs/LITE_LAUNCHER.md) and [comparison with other recompilation projects](docs/EXTERNAL_RECOMP_REVIEW.md).

For independent development and tests, see the [recompiler quickstart](recompiler/README.md).

## Documentation

- [Current roadmap and acceptance gates](docs/DEVELOPMENT_ROADMAP.md) — the single source of truth.
- [Documentation index](docs/README.md) — guides, architecture, benchmarks and historical records.
- [Low-end PC benchmark protocol](docs/LOW_END_BENCHMARK_PLAN.md).
- [Native optimization evidence](docs/NATIVE_FAST_PATHS_2026_12_09.md).
- [Development policy](CONTRIBUTING.md).

## Name and compatibility

mk8dx-lite is the public project name. The inherited `kartrecomp` executable, XDG/config/save directories, environment variables (`KARTRECOMP_*`), module names, release asset filenames and ABI remain unchanged. This avoids breaking existing installations or builds. Upstream integrations are not rebranded as fork releases until their release endpoints are verified.

## License and credits

This project is not affiliated with or endorsed by Nintendo. It ships no game data, keys, firmware or generated game code. Users supply their own legally obtained files. See [LEGAL.md](LEGAL.md) and [LICENSE](LICENSE).

The inherited engine retains selected Suyu/Eden GPL libraries. The project includes native runtime and graphics work and optional vendor upscaler integrations under their respective licenses. The original upstream feature descriptions are preserved in the [pre-rebrand README](README_UPSTREAM_REFERENCE.md).
