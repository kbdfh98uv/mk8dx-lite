#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify the renderer's borrowed attachment state against the synthetic driver."""

import argparse
import os
from pathlib import Path
import shlex
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("renderer", type=Path)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    src = args.renderer.read_text()
    begin = src.index("    bool BeginRendering(const PipelineWalkState& st) {")
    begin_end = src.index("    VkPipeline GetPipeline(", begin)
    end = src.index("    void EndRendering() {")
    end_end = src.index("\n    void PickAfterDraw(", end)
    # Only the two resume paths need this source guard. The draw path remains
    # independently covered by the attachment fixture below.
    pick = src[end_end:begin]
    capture = src[src.index("    void CaptureOpaqueColor("):src.index("    void NoteSceneTargets(")]
    assert pick.count("BeginRendering(st);") == 1
    assert capture.count("BeginRendering(st);") == 2
    template = Path(__file__).with_name("render_attachment_prefix_fixture.cpp").read_text()
    template = template.replace("struct Driver {", """using PipelineWalkState = DrawState;
struct Driver {""", 1)
    code = template.replace("/* EXACT_BEGIN_RENDERING */", src[begin:begin_end])
    code = code.replace("/* EXACT_END_RENDERING */", src[end:end_end])
    flags = (["-O1", "-fsanitize=address,undefined", "-fno-omit-frame-pointer", "-no-pie"]
             if args.sanitize else ["-O2"])
    with tempfile.TemporaryDirectory(prefix="mk8dx-render-pass-") as work:
        fixture = Path(work) / "fixture.cpp"
        binary = Path(work) / "fixture"
        fixture.write_text(code)
        compiler = shlex.split(os.environ.get("CXX", "c++"))
        subprocess.run([*compiler, "-std=c++20", *flags, str(fixture), "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True)


if __name__ == "__main__":
    main()
