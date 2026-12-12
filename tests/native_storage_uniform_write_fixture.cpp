// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <array>
#include <cassert>
#include <chrono>
#include <cstdio>
#include <cstdint>
#include <cstring>
#include <random>
#include <string_view>
#include <vector>

using u32 = std::uint32_t;
using u64 = std::uint64_t;
using VkShaderStageFlags = u32;
enum VkDescriptorType {
    VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER, VK_DESCRIPTOR_TYPE_STORAGE_BUFFER,
    VK_DESCRIPTOR_TYPE_UNIFORM_TEXEL_BUFFER, VK_DESCRIPTOR_TYPE_STORAGE_TEXEL_BUFFER,
    VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, VK_DESCRIPTOR_TYPE_STORAGE_IMAGE,
};
struct VkDescriptorSetLayoutBinding {
    u32 binding;
    VkDescriptorType type;
    u32 count;
    u32 stages;
    const void* samplers;
};
namespace Shader {
struct Info {
    static constexpr u32 MAX_CBUFS = 18;
    struct Descriptor { u32 index, count; };
    struct Storage { u32 cbuf_index, cbuf_offset, count; };
    std::vector<Descriptor> constant_buffer_descriptors;
    std::vector<Storage> storage_buffers_descriptors;
    std::vector<Descriptor> texture_buffer_descriptors, image_buffer_descriptors,
                            texture_descriptors, image_descriptors;
};
}

#include "native_storage_uniform_types.inc"

struct ProgramEntry {
    std::vector<DescriptorRef> descriptors;
    size_t draw_image_elements = 0;
    bool unsupported_resources = false;
};

#include "native_storage_uniform_append.inc"

struct BufferInfo { u64 offset; };
struct Write { const BufferInfo* pBufferInfo; };
struct OldCbuf { int stage; u32 slot; u64 offset; };

struct Run {
    ProgramEntry program;
    std::vector<VkDescriptorSetLayoutBinding> bindings;
    std::vector<Shader::Info> stages;
    std::vector<Write> writes;
    std::vector<BufferInfo> infos;
    std::vector<OldCbuf> shadow;
    std::vector<unsigned char> ring;
    explicit Run(std::vector<Shader::Info> input) : stages(std::move(input)) {
        u32 binding = 0;
        for (size_t i = 0; i < stages.size(); ++i)
            AppendProgramBindings(program, bindings, stages[i], 1u << i, i, binding);
        assert(binding == bindings.size());
        const auto n = bindings.size();
        writes.reserve(n);
        infos.reserve(n);
        shadow.reserve(n);
        ring.resize(64 * (n + 1));
        for (size_t i = 0; i < ring.size(); ++i) ring[i] = static_cast<unsigned char>(17 * i + i / 11);
    }

    template <bool New>
    [[gnu::noinline]] u64 Draw() {
        writes.clear();
        infos.clear();
        if constexpr (!New) shadow.clear();
        u64 hash = 0;
        for (const auto& d : program.descriptors) {
            const auto& stage = stages[d.stage_index];
            if (d.type == VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER) {
                const u64 offset = writes.size() * 64;
                if constexpr (!New)
                    shadow.push_back({d.stage_index, stage.constant_buffer_descriptors[d.desc_index].index, offset});
                infos.push_back({offset});
                writes.push_back({&infos.back()});
                hash = 31 * hash + offset;
            } else if (d.type == VK_DESCRIPTOR_TYPE_STORAGE_BUFFER) {
                const auto& sb = stage.storage_buffers_descriptors[d.desc_index];
                u64 address = 0;
                u32 size = 0;
                auto* ring_ptr = ring.data();
                if constexpr (New) {
                    #include "native_storage_uniform_read.inc"
                } else {
                    const auto it = std::find_if(shadow.rbegin(), shadow.rend(), [&](const OldCbuf& e) {
                        return e.stage == d.stage_index && e.slot == sb.cbuf_index;
                    });
                    if (it != shadow.rend()) {
                        std::memcpy(&address, ring_ptr + it->offset + sb.cbuf_offset, 8);
                        std::memcpy(&size, ring_ptr + it->offset + sb.cbuf_offset + 8, 4);
                    }
                }
                hash = 31 * (31 * hash + address) + size;
                writes.push_back({nullptr});
            } else {
                writes.push_back({nullptr});
            }
        }
        return hash;
    }

    void Verify() {
        std::vector<OldCbuf> seen;
        size_t images = 0;
        bool unsupported = false;
        for (size_t i = 0; i < bindings.size(); ++i) {
            const auto& d = program.descriptors[i];
            const auto& b = bindings[i];
            const auto& stage = stages[d.stage_index];
            assert(b.binding == i && b.stages == (1u << d.stage_index));
            assert(b.type == d.type && b.count == d.count && !b.samplers);
            if (d.type == VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER) images += d.count;
            if (d.type == VK_DESCRIPTOR_TYPE_UNIFORM_TEXEL_BUFFER ||
                d.type == VK_DESCRIPTOR_TYPE_STORAGE_TEXEL_BUFFER ||
                d.type == VK_DESCRIPTOR_TYPE_STORAGE_IMAGE) unsupported = true;
            u32 expected = kNoFallbackUniformWrite;
            if (d.type == VK_DESCRIPTOR_TYPE_STORAGE_BUFFER) {
                const auto slot = stage.storage_buffers_descriptors[d.desc_index].cbuf_index;
                const auto it = std::find_if(seen.rbegin(), seen.rend(), [&](const OldCbuf& e) {
                    return e.stage == d.stage_index && e.slot == slot;
                });
                if (it != seen.rend()) expected = static_cast<u32>(it->offset);
            }
            assert(d.fallback_uniform_write == expected);
            if (d.type == VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER)
                seen.push_back({d.stage_index, stage.constant_buffer_descriptors[d.desc_index].index, i});
        }
        assert(program.draw_image_elements == images && program.unsupported_resources == unsupported);
        assert(Draw<false>() == Draw<true>());
    }
};

int main(int argc, char** argv) {
    std::mt19937 gen(16083);
    if (argc > 1 && std::string_view(argv[1]) == "bench") {
        for (int ssbos : {0, 1, 4, 12}) {
            std::vector<Shader::Info> stages(2);
            for (auto& stage : stages) {
                for (int i = 0; i < 12; ++i) stage.constant_buffer_descriptors.push_back({static_cast<u32>(i), 1});
                for (int i = 0; i < ssbos; ++i) stage.storage_buffers_descriptors.push_back({static_cast<u32>(i % 6), 5, 1});
                stage.texture_descriptors.push_back({0, 3});
            }
            Run run(std::move(stages));
            run.Verify();
            const auto measure = [&]<bool New>() {
                const auto start = std::chrono::steady_clock::now();
                u64 result = 0;
                for (int i = 0; i < 120000; ++i) result += run.Draw<New>();
                const auto end = std::chrono::steady_clock::now();
                std::printf("%0.1f ns (%llu) ", std::chrono::duration<double, std::nano>(end - start).count() / 120000, static_cast<unsigned long long>(result));
            };
            for (int n = 0; n < 5; ++n) {
                std::printf("SSBOs/stage %d %s: ", ssbos, n % 2 ? "new-old" : "old-new");
                if (n % 2) { measure.operator()<true>(); measure.operator()<false>(); }
                else { measure.operator()<false>(); measure.operator()<true>(); }
                std::puts("");
            }
        }
        return 0;
    }
    for (int trial = 0; trial < 16384; ++trial) {
        std::vector<Shader::Info> stages(gen() % 7);
        for (auto& s : stages) {
            for (u32 i = gen() % 19; i; --i)
                s.constant_buffer_descriptors.push_back({static_cast<u32>(gen() % 18), 1u});
            for (u32 i = gen() % 13; i; --i)
                s.storage_buffers_descriptors.push_back({static_cast<u32>(gen() % 32), static_cast<u32>(gen() % 53), 1u});
            if (gen() % 2) s.texture_descriptors.push_back({0, static_cast<u32>(gen() % 9 + 1)});
            if (gen() % 3 == 0) s.image_buffer_descriptors.push_back({0, 1});
            if (gen() % 3 == 0) s.texture_buffer_descriptors.push_back({0, 1});
            if (gen() % 3 == 0) s.image_descriptors.push_back({0, 1});
        }
        Run(std::move(stages)).Verify();
    }
    std::puts("PASS exact storage fallback and binding order: 16384 synthetic programs");
}
