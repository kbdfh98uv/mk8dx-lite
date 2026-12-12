// SPDX-License-Identifier: GPL-3.0-or-later
#include "low_spec_parallel.h"
#include <cassert>
#include <cstdint>
#include <map>
#include <set>
#include <string>
#include <tuple>
#include <vector>

using CodeRef = std::tuple<std::string, std::uint64_t, std::uint32_t, std::string>;
using Refs = std::set<CodeRef>;
using Index = std::map<std::string, Refs>;

static void Exercise(std::size_t count, std::size_t workers) {
    Index by_file;
    for (std::size_t i = count; i-- > 0;) {
        // Long, non-SSO keys also detect unintended copies by address.
        const auto file = std::string(96, 'p') + std::to_string(i);
        for (std::uint32_t j = 16; j-- > 0;) {
            const auto path = file + '@' + std::to_string(j);
            const auto sha = std::string(40, 'a' + (i + j) % 26);
            by_file[file].emplace(path, 32 * j, 128 + j, sha);
            by_file[file].emplace(path, 32 * j, 128 + j, sha);
        }
    }
    const std::vector<std::pair<std::string, Refs>> baseline(by_file.begin(), by_file.end());
#include "native_precompile_index.inc"
    assert(files.size() == baseline.size());
    std::vector<unsigned> completed(count);
    KartRecomp::LowSpec::RunJobs(files.size(), workers, [&](std::size_t i) {
#include "native_precompile_walk.inc"
        assert(file == baseline[i].first && refs == baseline[i].second);
        assert(&file == &by_file.find(file)->first && &refs == &by_file.at(file));
        assert(refs.size() == 16);
        completed[i] = 1;
    });
#include "native_precompile_release.inc"
    assert(files.empty() && by_file.empty());
    for (const auto value : completed) assert(value == 1);
}

int main() {
    for (const auto workers : {1, 2, 8, 16}) {
        for (const auto files : {0, 1, 17, 256}) Exercise(files, workers);
    }
}
