// SPDX-License-Identifier: GPL-3.0-or-later
#include <algorithm>
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <vector>

using u8 = std::uint8_t;
using u32 = std::uint32_t;
using u64 = std::uint64_t;
#include "native_texture_handle_cbuf.inc"

static void Test(std::size_t bytes, const std::array<u64, 32>& handles) {
    for (const std::size_t skew : {0, 1, 4, 15, 31}) {
        // Include guard bytes before and after the destination, including when the
        // buffer ends partway through a handle. Never copy a partial handle.
        const auto start = 32 + skew;
        std::vector<u8> expected(start + bytes + 32, 0xA5), actual = expected;
        auto* dst = expected.data() + start;
        std::memset(dst, 0, bytes);
        for (std::size_t i = 0; i < 32 && kTextureHandleBase + (i + 1) * 8 <= bytes; ++i) {
            std::memcpy(dst + kTextureHandleBase + i * 8, &handles[i], 8);
        }
        WriteTextureHandleCbuf(actual.data() + start, bytes, handles);
        assert(actual == expected);
    }
}

int main() {
    std::array<u64, 32> handles{};
    u64 seed = 0x5E6C171BC4F9DF03;
    for (auto& h : handles) {
        seed ^= seed << 13;
        seed ^= seed >> 7;
        seed ^= seed << 17;
        h = seed;
    }
    for (std::size_t bytes = 0; bytes <= 1024; ++bytes) Test(bytes, handles);
    for (const std::size_t bytes : {2048, 4096, 32768, 65535, 65536}) Test(bytes, handles);
    handles.fill(0);
    for (const std::size_t bytes : {16, 32, 48, 160, 288, 1024, 65536}) Test(bytes, handles);
}
