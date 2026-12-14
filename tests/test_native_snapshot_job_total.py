#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Test exact Submit byte accounting against the queued jobs in a patched renderer."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

src = Path(sys.argv[1]).read_text()
body = src.split("        const Profile::WallTimer t_submit;", 1)[1]
body = body.split("        if (Profile::enabled) {", 1)[0]
assert body.count("snap_pool.Run(") == 1
harness = r"""
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <limits>
#include <map>
#include <tuple>
#include <vector>

using u8 = std::uint8_t;
using u64 = std::uint64_t;
enum class Op { Draw, UpdateUniformBuffer, CopyBufferToTexture, BindVertexBuffer,
                BindUniformBuffer, BindStorageBuffer };
struct Extra { std::vector<u8> bytes; };
struct Command {
    Op op;
    u64 address, size, raw;
    std::vector<u64> words;
    Extra extra;
    bool is_static{};
    const Extra& Ex() const { return extra; }
};
namespace Profile { struct WallTimer {}; }
namespace LowSpec {
bool UniformUpdateCoversSeed(u64 offset, size_t count, size_t seed) {
    return offset == 0 && count >= seed;
}
}
struct RangeIndex {
    std::map<std::pair<u64,u64>,size_t> offsets;
    void Clear() { offsets.clear(); }
};
struct Arena {
    std::vector<u8> bytes;
    size_t grow(size_t count) {
        const auto at = bytes.size();
        bytes.resize(at + count);
        return at;
    }
    auto* data() { return bytes.data(); }
};
struct FrameCommand { const Command* cmd; size_t snap{}, snap_size{}; };
struct Job { u64 gpu; size_t at; u64 bytes; };
void ReserveFrameCommands(std::vector<FrameCommand>& list, size_t n) {
    list.reserve(list.size() + n);
}
u64 CopySourceBytes(const Command& cmd) { return cmd.size; }
struct Pool {
    u64 total{};
    void Run(const std::vector<Job>& jobs, u8*, u64 bytes) {
        u64 sum{};
        for (const auto& j : jobs) sum += j.bytes;
        assert(bytes == sum);
        total = bytes;
    }
};
struct Fixture {
    struct { std::vector<FrameCommand> commands; Arena snapshot; size_t submits{}, guest_draws{}; } building;
    RangeIndex snap_dedupe;
    std::vector<Job> snap_jobs;
    Pool snap_pool;
    const std::map<u64,bool>& static_vertices;
    static constexpr u64 kVertexSnapshotMax = 256 * 1024;
    bool VertexBufferIsStatic(u64 addr, u64) const { return static_vertices.at(addr); }
    std::pair<size_t,bool> SnapshotOnce(u64 addr,u64 bytes) {
        auto [it,fresh] = snap_dedupe.offsets.try_emplace({addr,bytes});
        if (fresh) it->second = building.snapshot.grow((bytes + 15) & ~u64{15});
        return {it->second,fresh};
    }
    void submit(const std::vector<const Command*>& commands) {
BODY
    }
};

int main() {
    std::map<u64,bool> stat{{3,false},{4,true}};
    for (size_t n : {1u, 10u, 101u, 307u}) for (size_t mix=0; mix<64; ++mix) {
        Fixture f{{},{},{},{},stat};
        for (size_t pass=0; pass<3; ++pass) {
            std::vector<Command> commands;
            if (mix & 1) commands.push_back({Op::UpdateUniformBuffer,1,127,3,{},{{7,8}}});
            if (mix & 2) commands.push_back({Op::CopyBufferToTexture,2,4097,0,std::vector<u64>(10),{}});
            if (mix & 4) commands.push_back({Op::BindVertexBuffer,3,65,0,{},{}});
            if (mix & 8) commands.push_back({Op::BindVertexBuffer,4,65,0,{},{}});
            if (mix & 16) commands.push_back({Op::BindUniformBuffer,5,257,0,{},{}});
            if (mix & 32) commands.push_back({Op::BindStorageBuffer,5,257,0,{},{}});
            commands.push_back({Op::UpdateUniformBuffer,6,2,0,{},{{7,8}}});
            commands.push_back({Op::CopyBufferToTexture,7,0,0,std::vector<u64>(10),{}});
            std::vector<const Command*> ptrs;
            for (size_t k=0;k<n;++k) for (auto& c : commands) ptrs.push_back(&c);
            f.submit(ptrs);
            const bool disable = std::getenv("KARTRECOMP_NO_UBO_SNAPSHOT") != nullptr;
            assert(f.snap_pool.total == ((mix & 1 ? 127 : 0) + (mix & 2 ? 4097 : 0))*n
                  + (mix & 4 ? 65 : 0) + ((mix & 48) && !disable ? 257 : 0));
            f.building.commands.clear();
        }
    }
    std::cout << "768 submit mixes agree with the exact queued byte counts\n";
}
"""
with tempfile.TemporaryDirectory() as tmp:
    source = Path(tmp) / "fixture.cpp"
    exe = Path(tmp) / "fixture"
    source.write_text(harness.replace("BODY", body))
    subprocess.run([os.environ.get("CXX", "g++"), "-std=c++20", "-O2", "-fno-pie", "-no-pie",
                    "-fsanitize=address,undefined", str(source), "-o", str(exe)], check=True)
    env = dict(os.environ, ASAN_OPTIONS="detect_leaks=0")
    env.pop("KARTRECOMP_NO_UBO_SNAPSHOT", None)
    subprocess.run([str(exe)], env=env, check=True)
    subprocess.run([str(exe)], env=dict(env, KARTRECOMP_NO_UBO_SNAPSHOT="1"), check=True)
