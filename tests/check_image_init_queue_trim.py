#!/usr/bin/env python3
"""Exercise the renderer image-init queue on synthetic burst/quiet frames."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    source = Path(sys.argv[1]).read_text()
    methods = source[source.index("    void QueueImageInit(Image& img)"):
                     source.index("    // These are independent newly allocated images")]
    state_start = source.index("    std::vector<Image*> pending_init;")
    state_end = source.index("    std::vector<Image*> drawn_targets;", state_start)
    harness = r"""
#include <cassert>
#include <cstdint>
#include <iostream>
#include <vector>
using std::size_t;
using u8 = std::uint8_t;
struct Image { size_t pending_init_slot = 0; };
struct Queue {
""" + source[state_start:state_end] + methods + r"""
    void drop_batch(std::vector<Image>& batch) {
        // Removing arbitrary slots leaves surviving one-based positions stable.
        for (size_t i = 1; i < batch.size(); i += 2) ForgetImageInit(&batch[i]);
        for (size_t i = 0; i < batch.size(); i += 2) {
            assert(NeedsImageInit(&batch[i]));
            assert(batch[i].pending_init_slot == i + 1 && pending_init[i] == &batch[i]);
        }
        for (size_t i = 0; i < batch.size(); i += 2) ForgetImageInit(&batch[i]);
        assert(pending_init.empty());
        for (auto& img : batch) assert(!NeedsImageInit(&img) && img.pending_init_slot == 0);
    }

    void frame(std::vector<Image>& batch) {
        for (auto& img : batch) QueueImageInit(img);
        drop_batch(batch);
        TrimPendingImageInit();
    }
};

int main() {
    Queue q;
    std::vector<Image> huge(65536), normal(32), medium(4096), reset(1025);
    q.frame(normal);
    const auto ordinary_capacity = q.pending_init.capacity();
    for (int i = 0; i < 240; ++i) q.frame(normal);
    assert(ordinary_capacity == 32 && q.pending_init.capacity() == ordinary_capacity);
    q.frame(huge);
    const auto peak = q.pending_init.capacity();
    assert(peak * sizeof(Image*) >= 524288);
    for (int i = 0; i < 119; ++i) q.frame(normal);
    assert(q.pending_init.capacity() == peak);

    // A live queue must never be exchanged or consume the last quiet tick.
    q.QueueImageInit(normal[0]);
    auto* base = q.pending_init.data();
    for (int i = 0; i < 140; ++i) q.TrimPendingImageInit();
    assert(q.pending_init.data() == base && q.NeedsImageInit(&normal[0]));
    q.ForgetImageInit(&normal[0]);

    // A new smaller but still substantial burst resets the countdown.
    q.frame(reset);
    for (int i = 0; i < 119; ++i) q.frame(normal);
    assert(q.pending_init.capacity() == peak);
    q.frame(normal);
    assert(q.pending_init.empty() && q.pending_init.capacity() == 0);
    q.frame(normal);
    assert(q.pending_init.capacity() == ordinary_capacity);
    q.frame(medium);
    const auto medium_capacity = q.pending_init.capacity();
    assert(medium_capacity >= 4096);
    // Moderate queues are not candidates for shrinking.
    for (int i = 0; i < 240; ++i) q.frame(normal);
    assert(q.pending_init.capacity() == medium_capacity);
    std::cout << "PASS: retained pointer storage " << peak * sizeof(Image*)
              << " -> 0 -> " << ordinary_capacity * sizeof(Image*) << " bytes\n";
}
"""
    with tempfile.TemporaryDirectory() as tmp:
        cpp, exe = Path(tmp) / "test.cpp", Path(tmp) / "test"
        cpp.write_text(harness)
        subprocess.run([os.environ.get("CXX", "c++"), "-std=c++20", "-O1", "-g", "-Wall",
                        "-Wextra", "-Werror", "-fno-pie", "-no-pie",
                        "-fsanitize=address,undefined", str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
