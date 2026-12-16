#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the renderer's deferred-draw guard and allocation block with a mock driver."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile


DRIVER = r"""
#include <cassert>
#include <cstdlib>
#include <iostream>
#include <map>
#include <string>
#include <vector>
using u32 = unsigned;
constexpr int VK_NULL_HANDLE = 0, VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO = 1;
constexpr int VK_SUCCESS = 0;
struct VkDescriptorSetAllocateInfo { int type; int descriptorSetCount{}, *pSetLayouts{}; };
struct Write { int item, dstSet{}; };
struct Program { bool push; int set_layout; };
struct Fixture {
    bool hit_deferred = false, fail = false;
    int skip_deferred = 0, skip_descriptors = 0, descriptor_cache_hits = 0;
    int built = 0, attempts = 0, updated = 0, device = 1;
    std::string draw_descriptor_key;
    using Cache = std::map<std::string, int>;
    Cache descriptor_cache;
    struct Memo {
        const Cache::value_type* last = nullptr;
        int Find(const Cache& c, const std::string& key) const {
            if (last && last->first == key) return last->second;
            const auto found = c.find(key);
            return found == c.end() ? 0 : found->second;
        }
    } allocated_descriptor_memo;
    struct Driver {
        int& updates;
        void vkUpdateDescriptorSets(int device, u32 count, const Write* writes, int, const void*) {
            assert(device == 1 && count == 1 && writes[0].dstSet);
            ++updates;
        }
    } vk{updated};
    void BuildAllocatedDescriptorKey(std::string& key, int layout, const std::vector<Write>& writes) {
        ++built;
        key = std::to_string(layout) + ":" + std::to_string(writes.at(0).item);
    }
    int AllocateFlightDescriptors(const VkDescriptorSetAllocateInfo& info, int* set) {
        assert(info.descriptorSetCount == 1 && info.pSetLayouts);
        ++attempts;
        if (fail) return 1;
        *set = attempts;
        return VK_SUCCESS;
    }
    bool Draw(bool push, bool deferred, int item) {
        Program program{push, 7};
        auto* prog = &program;
        std::vector<Write> writes{{item}};
        int set = VK_NULL_HANDLE;
        hit_deferred = deferred;
        // The caller has already resolved all descriptors and marked deferrals.
        // BLOCK
        return push || set != VK_NULL_HANDLE;
    }
};
int main() {
    Fixture f;
    // A burst of distinct deferred draws must not consume flight descriptors.
    for (int i = 0; i != 128; ++i) assert(!f.Draw(false, true, i));
    assert(f.skip_deferred == 128 && f.built == 0 && f.attempts == 0 && f.updated == 0);
    assert(f.descriptor_cache.empty() && !f.allocated_descriptor_memo.last);
    f.fail = true;
    assert(!f.Draw(false, true, 7));
    assert(f.skip_deferred == 129 && f.skip_descriptors == 0 && f.attempts == 0);
    assert(!f.Draw(false, false, 7));
    assert(f.skip_descriptors == 1 && f.attempts == 1 && f.updated == 0);
    f.fail = false;
    assert(f.Draw(false, false, 7)); // texture ready: allocate and retain
    assert(!f.Draw(false, true, 7)); // existing cache and optional memo unchanged
    assert(f.Draw(false, false, 7)); // ordinary cache hit
    assert(f.built == 3 && f.attempts == 2 && f.updated == 1);
    assert(f.descriptor_cache.size() == 1 && f.descriptor_cache_hits == 1);
    assert(!f.Draw(true, true, 8) && f.Draw(true, false, 8));
    assert(f.skip_deferred == 131 && f.skip_descriptors == 1 && f.updated == 1);
    std::cout << "PASS: 128 deferred draws, no allocated sets; ready/failure/hit/push paths verified\n";
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('renderer', type=Path)
    parser.add_argument('--sanitize', action='store_true')
    args = parser.parse_args()
    source = args.renderer.read_text()
    alloc = source.index('        if (!prog->push) {\n            std::string& key = draw_descriptor_key;')
    guard = source.index('        if (hit_deferred) {')
    end = source.index('        if (!BeginRendering(st)) {', max(alloc, guard))
    start = min(alloc, guard)
    with tempfile.TemporaryDirectory() as tmp:
        test = Path(tmp) / 'probe.cpp'
        exe = Path(tmp) / 'probe'
        test.write_text(DRIVER.replace('        // BLOCK', source[start:end], 1))
        flags = ['-fsanitize=address,undefined', '-fno-omit-frame-pointer', '-no-pie'] if args.sanitize else []
        subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++20', '-O2', *flags,
                        str(test), '-o', str(exe)], check=True)
        for memo in ('0', '1'):
            env = dict(os.environ, KARTRECOMP_NATIVE_ALLOCATED_SET_MEMO=memo)
            subprocess.run([str(exe)], env=env, check=True)


if __name__ == '__main__':
    main()
