// SPDX-License-Identifier: GPL-3.0-or-later
// Tests for kart_runtime/native_fs.h: nn::fs rules (paths, handles, results, directory entries) over an in-memory tree.
#include "../native_fs.h"

#include <cassert>
#include <cstdio>

using KartRuntime::NativeFs;

namespace {

class FakeTree : public NativeFs::Tree {
public:
    std::map<std::string, std::string> files{{"Course/a.bin", "0123456789"}, {"Course/b.bin", "xy"}, {"top.txt", "hello"}};
    std::vector<std::string> dirs{"", "Course", "Course/Empty"};
    std::map<int64_t, std::string> open;
    int64_t next = 0;
    size_t listed_dirs = 0, listed_files = 0;

    int64_t OpenFile(const std::string& p) override {
        const auto it = files.find(p);
        if (it == files.end()) return -1;
        open[next] = p;
        return next++;
    }
    void CloseFile(int64_t id) override { open.erase(id); }
    uint64_t FileSize(int64_t id) override { return files[open.at(id)].size(); }
    uint64_t ReadFile(int64_t id, uint64_t off, void* out, uint64_t size) override {
        const std::string& d = files[open.at(id)];
        const uint64_t n = std::min<uint64_t>(size, d.size() - off);
        std::memcpy(out, d.data() + off, n);
        return n;
    }
    bool IsDirectory(const std::string& p) override { return std::find(dirs.begin(), dirs.end(), p) != dirs.end(); }
    bool List(const std::string& p, bool want_dirs, bool want_files, std::vector<Entry>& out) override {
        if (!IsDirectory(p)) return false;
        const std::string prefix = p.empty() ? "" : p + "/";
        if (want_dirs) {
            for (const auto& d : dirs) {
                ++listed_dirs;
                if (!d.empty() && d.starts_with(prefix) && d.find('/', prefix.size()) == std::string::npos && d != p)
                    out.push_back({d.substr(prefix.size()), true, 0});
            }
        }
        if (want_files) {
            for (const auto& [f, data] : files) {
                ++listed_files;
                if (f.starts_with(prefix) && f.find('/', prefix.size()) == std::string::npos)
                    out.push_back({f.substr(prefix.size()), false, data.size()});
            }
        }
        return true;
    }
};

// Preserve the earlier component-stack behavior as an independent oracle.
bool ReferenceSplit(std::string_view path, std::string& mount, std::string& rel) {
    const auto colon = path.find(':');
    if (colon == std::string_view::npos || colon == 0) return false;
    mount = path.substr(0, colon);
    std::vector<std::string_view> parts;
    auto rest = path.substr(colon + 1);
    while (!rest.empty()) {
        const auto slash = rest.find_first_of("/\\");
        const auto part = rest.substr(0, slash);
        rest = slash == std::string_view::npos ? std::string_view{} : rest.substr(slash + 1);
        if (part.empty() || part == ".") continue;
        if (part == "..") {
            if (!parts.empty()) parts.pop_back();
        } else {
            parts.push_back(part);
        }
    }
    rel.clear();
    for (const auto part : parts) {
        if (!rel.empty()) rel += '/';
        rel += part;
    }
    return true;
}

void CheckPaths(NativeFs& fs) {
    const std::string long_mount = "rom_alt_content_read_only";
    fs.Mount(long_mount, std::make_shared<FakeTree>());
    uint32_t seed = 0xf3912e47;
    const auto next = [&] {
        seed = seed * 1664525u + 1013904223u;
        return seed >> 8;
    };
    constexpr std::string_view starts[] = {"rom:", "save:", ":", "", "rom_alt_content_read_only:"};
    constexpr std::string_view pieces[] = {"", ".", "..", "...", "x", "abc def", "name:part", "a_very_long_component"};
    constexpr std::string_view separator[] = {"", "/", "\\", "//", "/\\", "\\\\"};
    std::string mount, rel;
    for (int i = 0; i < 16384; ++i) {
        std::string path(starts[next() % std::size(starts)]);
        const auto components = next() % 24;
        for (uint32_t j = 0; j < components; ++j) {
            path += separator[next() % std::size(separator)];
            path += pieces[next() % std::size(pieces)];
        }
        std::string expected_mount = "sentinel", expected_rel = "sentinel";
        mount = rel = "sentinel";
        const bool valid = ReferenceSplit(path, expected_mount, expected_rel);
        assert(NativeFs::Split(path, &mount, &rel) == valid);
        assert(mount == expected_mount && rel == expected_rel);
        assert(fs.Handles(path) == (valid && (mount == "rom" || mount == long_mount)));
    }
    uint64_t h = 0;
    assert(fs.OpenFile("rom_alt_content_read_only:\\Course//Empty/../a.bin", 1, &h) == 0);
    fs.CloseFile(h);
    assert(fs.Unmount(long_mount) && !fs.Handles("rom_alt_content_read_only:/Course/a.bin"));
}

void CheckDirectoryFilters() {
    NativeFs fs;
    auto tree = std::make_shared<FakeTree>();
    fs.Mount("rom", tree);
    tree->dirs = {"", "Course", "Course/B", "Course/A", "Course/A/Child"};
    tree->files.clear();
    for (size_t i = 0; i < 2048; ++i) {
        tree->files.emplace("Course/file_" + std::to_string(i), std::string(i % 17, 'x'));
    }
    constexpr size_t chunk = 13;
    std::vector<uint8_t> raw(NativeFs::EntrySize * chunk);
    for (const int mode : {1, 2, 3, static_cast<int>(0x80000001u), static_cast<int>(0x80000002u),
                           static_cast<int>(0x80000003u)}) {
        const size_t ndir = (mode & 1) ? 2 : 0, nfile = (mode & 2) ? tree->files.size() : 0;
        tree->listed_dirs = tree->listed_files = 0;
        uint64_t d = 0;
        assert(fs.OpenDirectory("rom:/Course", mode, &d) == 0);
        assert(tree->listed_dirs == (ndir ? tree->dirs.size() : 0));
        assert(tree->listed_files == nfile);
        size_t index = 0;
        auto file = tree->files.begin();
        for (;;) {
            int64_t got = -1;
            assert(fs.ReadDirectory(d, raw.data(), chunk, &got) == 0 && got >= 0 && got <= static_cast<int64_t>(chunk));
            if (!got) break;
            for (int64_t i = 0; i < got; ++i, ++index) {
                auto* bytes = raw.data() + static_cast<size_t>(i) * NativeFs::EntrySize;
                const std::string name(reinterpret_cast<char*>(bytes));
                int64_t size = -1;
                std::memcpy(&size, bytes + 0x308, sizeof(size));
                if (index < ndir) {
                    // Preserve tree order, not lexical sorting of subdirectories.
                    assert(name == (index == 0 ? "B" : "A") && bytes[0x304] == 0 && size == 0);
                } else {
                    assert(file != tree->files.end());
                    assert(name == file->first.substr(7) && bytes[0x304] == 1 &&
                           size == static_cast<int64_t>(file->second.size()));
                    ++file;
                }
            }
        }
        assert(index == ndir + nfile);
        fs.CloseDirectory(d);
    }
    uint64_t empty = 0;
    int64_t got = -1;
    assert(fs.OpenDirectory("rom:/Course/A", 2, &empty) == 0);
    assert(fs.ReadDirectory(empty, raw.data(), chunk, &got) == 0 && got == 0);
    fs.CloseDirectory(empty);
}

} // namespace

int main() {
    CheckDirectoryFilters();
    NativeFs fs;
    auto tree = std::make_shared<FakeTree>();
    fs.Mount("rom", tree);
    CheckPaths(fs);

    std::string mount, rel;
    assert(NativeFs::Split("rom:/a//b/./c/../d", &mount, &rel) && mount == "rom" && rel == "a/b/d");
    assert(NativeFs::Split("rom:/", &mount, &rel) && rel.empty());
    assert(!NativeFs::Split("/no/mount", &mount, &rel));
    assert(fs.Handles("rom:/top.txt") && !fs.Handles("save:/x") && !fs.Handles("plain"));

    uint64_t h = 0;
    assert(fs.OpenFile("rom:/Course/a.bin", 1, &h) == NativeFs::ResultSuccess && NativeFs::IsOurs(h));
    assert(!NativeFs::IsOurs(0x0000'0080'1234'5678ull));
    int64_t size = 0;
    assert(fs.GetFileSize(h, &size) == 0 && size == 10);
    char buf[16]{};
    uint64_t read = 0;
    assert(fs.ReadFile(h, 4, buf, 16, &read) == 0 && read == 6 && std::memcmp(buf, "456789", 6) == 0);
    assert(fs.ReadFile(h, 10, buf, 4, &read) == 0 && read == 0);                 // at the end: nothing, no error
    assert(fs.ReadFile(h, 11, buf, 4, &read) == NativeFs::ResultOutOfRange);    // past the end
    assert(fs.ReadFileExact(h, 8, buf, 2) == 0 && buf[0] == '8');
    assert(fs.ReadFileExact(h, 8, buf, 3) == NativeFs::ResultOutOfRange);
    fs.CloseFile(h);
    assert(tree->open.empty());

    assert(fs.OpenFile("rom:/Course/missing.bin", 1, &h) == NativeFs::ResultPathNotFound);
    assert(fs.OpenFile("rom:/Course", 1, &h) == NativeFs::ResultPathNotFound); // a directory
    assert(fs.OpenFile("rom:/top.txt", 3, &h) == NativeFs::ResultUnsupportedOperation);

    int type = -1;
    assert(fs.GetEntryType("rom:/Course", &type) == 0 && type == 0);
    assert(fs.GetEntryType("rom:/Course/b.bin", &type) == 0 && type == 1);
    assert(fs.GetEntryType("rom:/nothing", &type) == NativeFs::ResultPathNotFound);
    assert(tree->open.empty());

    uint64_t d = 0;
    assert(fs.OpenDirectory("rom:/Course", 3, &d) == 0 && NativeFs::IsOurs(d));
    std::vector<uint8_t> entries(NativeFs::EntrySize * 2);
    int64_t count = 0;
    assert(fs.ReadDirectory(d, entries.data(), 2, &count) == 0 && count == 2);
    assert(std::string(reinterpret_cast<char*>(entries.data())) == "Empty" && entries[0x304] == 0); // directories first
    assert(std::string(reinterpret_cast<char*>(entries.data() + NativeFs::EntrySize)) == "a.bin");
    assert(entries[NativeFs::EntrySize + 0x304] == 1);
    int64_t esize = 0;
    std::memcpy(&esize, entries.data() + NativeFs::EntrySize + 0x308, 8);
    assert(esize == 10);
    assert(fs.ReadDirectory(d, entries.data(), 2, &count) == 0 && count == 1); // b.bin
    assert(fs.ReadDirectory(d, entries.data(), 2, &count) == 0 && count == 0);
    fs.CloseDirectory(d);
    assert(fs.OpenDirectory("rom:/", 2, &d) == 0); // files only
    assert(fs.ReadDirectory(d, entries.data(), 2, &count) == 0 && count == 1);
    assert(std::string(reinterpret_cast<char*>(entries.data())) == "top.txt");
    fs.CloseDirectory(d);
    assert(fs.OpenDirectory("rom:/top.txt", 3, &d) == NativeFs::ResultPathNotFound);
    assert(fs.OpenCount() == 0);

    // A file stays readable after its mount is gone (the tree is kept alive by the open file).
    assert(fs.OpenFile("rom:/top.txt", 1, &h) == 0);
    fs.Unmount("rom");
    assert(fs.ReadFileExact(h, 0, buf, 5) == 0 && std::memcmp(buf, "hello", 5) == 0);
    fs.CloseFile(h);
    assert(!fs.Handles("rom:/top.txt"));
    // Contributor's shared capacity test; also check rejected directory opens and zero capacity.
    {
        NativeFs bounded{2};
        auto t = std::make_shared<FakeTree>();
        bounded.Mount("rom", t);
        assert(bounded.Capacity() == 2);
        uint64_t h1 = 0, h2 = 0, h3 = 0;
        assert(bounded.OpenFile("rom:/top.txt", 1, &h1) == 0);
        assert(bounded.OpenDirectory("rom:/", 2, &h2) == 0);
        assert(bounded.OpenCount() == 2);
        const size_t open_before = t->open.size();
        assert(bounded.OpenFile("rom:/Course/a.bin", 1, &h3) == NativeFs::ResultTooManyOpenFiles);
        assert(bounded.OpenDirectory("rom:/", 2, &h3) == NativeFs::ResultTooManyOpenFiles);
        assert(h3 == 0 && t->open.size() == open_before);
        assert(bounded.OpenCount() == 2);
        bounded.CloseDirectory(h2);
        assert(bounded.OpenFile("rom:/Course/a.bin", 1, &h3) == 0 && NativeFs::IsOurs(h3));
        bounded.CloseFile(h1);
        bounded.CloseFile(h3);
        assert(bounded.OpenCount() == 0 && t->open.empty());
        NativeFs zero{0};
        zero.Mount("rom", t);
        assert(zero.OpenFile("rom:/top.txt", 1, &h3) == NativeFs::ResultTooManyOpenFiles);
        assert(zero.OpenDirectory("rom:/", 2, &h3) == NativeFs::ResultTooManyOpenFiles);
        assert(t->open.empty() && zero.OpenCount() == 0);
    }

    std::printf("native_fs: all tests passed\n");
    return 0;
}
