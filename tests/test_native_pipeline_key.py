#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check exact graphics-pipeline key bytes from an assembled engine source tree."""

import argparse
import os
from pathlib import Path
import shlex
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source_tree", type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    root = args.source_tree.resolve()
    original = (root / "src/suyu_cmd/native_gpu/vk_shadow_backend.cpp").read_text()
    start = original.index("    static void PipelineKeyInto(")
    end = original.index("    /// Recorder", start)
    # The fixture models only fields read by the production walker.
    key_function = original[start:end].replace("const PipelineWalkState&", "const DrawState&")
    template = Path(__file__).with_name("pipeline_key_fixture.cpp").read_text()
    with tempfile.TemporaryDirectory(prefix="mk8dx-pipeline-key-") as folder:
        source = Path(folder) / "fixture.cpp"
        exe = Path(folder) / "fixture"
        source.write_text(template.replace("/* EXACT_PIPELINE_KEY */", key_function))
        flags = (["-O1", "-fsanitize=address,undefined", "-fno-omit-frame-pointer", "-no-pie"]
                 if args.sanitize else ["-O2"])
        cmd = shlex.split(os.environ.get("CXX", "c++"))
        subprocess.run([*cmd, "-std=c++20", *flags, "-I", str(root), str(source), "-o", str(exe)], check=True)
        for mode in ("0", "1"):
            subprocess.run([str(exe)], check=True, env={**os.environ, "KARTRECOMP_NATIVE_DEPTH_KEY": mode})


if __name__ == "__main__":
    main()
