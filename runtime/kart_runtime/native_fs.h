// SPDX-License-Identifier: GPL-3.0-or-later
// kart-recomp runtime: the game's read-only content files through the console SDK's nn::fs calls, natively
// (docs/NATIVE_ENGINE.md, "native file system").
//
// The game mounts its content ("rom:") and opens, reads, sizes and lists files there with nn::fs::OpenFile / ReadFile /
// GetFileSize / GetEntryType / OpenDirectory / ReadDirectory. On the console the SDK parses the RomFS image itself and reads it
// through the file system service. Here those calls are answered from a host tree (`Tree`: the game's RomFS with mods applied,
// given by the engine), with the SDK's rules: "<mount>:/path" names, file and directory handles, the result codes the game
// checks, and the 0x310-byte directory entries. Paths on other mounts (save data, add-on content) are not ours: the caller
// lets the SDK handle them.
//
// Standard library only (tests: tests/test_native_fs.cpp).
#pragma once

#include <algorithm>
#include <cstdint>
#include <cstring>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <string_view>
#include <vector>

namespace KartRuntime {

class NativeFs {
public:
    /// The content tree. Paths are normalised: no mount name, components joined by '/', no leading '/' ("" = the root).
    class Tree {
    public:
        struct Entry {
            std::string name;
            bool directory = false;
            uint64_t size = 0;
        };
        virtual ~Tree() = default;
        /// An id for the file at `path`, or -1 when there is no such file.
        virtual int64_t OpenFile(const std::string& path) = 0;
        virtual void CloseFile(int64_t id) = 0;
        virtual uint64_t FileSize(int64_t id) = 0;
        /// Reads up to `size` bytes at `offset`; returns how many were read.
        virtual uint64_t ReadFile(int64_t id, uint64_t offset, void* out, uint64_t size) = 0;
        virtual bool IsDirectory(const std::string& path) = 0;
        /// Requested entries in SDK order: subdirectories before files. False only if the path isn't a directory.
        virtual bool List(const std::string& path, bool want_dirs, bool want_files, std::vector<Entry>& out) = 0;
    };

    // nn::Result values (module 2 = fs).
    static constexpr uint32_t ResultSuccess = 0;
    static constexpr uint32_t ResultPathNotFound = 2 | (1u << 9);
    static constexpr uint32_t ResultOutOfRange = 2 | (3001u << 9);
    static constexpr uint32_t ResultInvalidOpenMode = 2 | (6200u << 9);
    static constexpr uint32_t ResultUnsupportedOperation = 2 | (6300u << 9);
    /// Runtime-chosen exhaustion result; not verified against console firmware.
    static constexpr uint32_t ResultTooManyOpenFiles = 2 | (9001u << 9);

    /// Handle values never collide with the SDK's (which are game heap addresses, below 2^39).
    static constexpr uint64_t HandleTag = 0x4B52000000000000ull; // "KR"
    static bool IsOurs(uint64_t handle) { return (handle & 0xFFFF000000000000ull) == HandleTag; }

    static constexpr size_t EntrySize = 0x310; ///< nn::fs::DirectoryEntry
    static constexpr size_t EntryNameMax = 0x300;

    /// Shared file/directory handle budget; not a verified title requirement.
    static constexpr size_t DefaultCapacity = 512;
    explicit NativeFs(size_t capacity = DefaultCapacity) : max_open{capacity} {}

    /// MountRom: `name` now refers to `tree`.
    void Mount(const std::string& name, std::shared_ptr<Tree> tree) {
        std::scoped_lock lk{mutex};
        mounts[name] = std::move(tree);
    }
    bool Unmount(const std::string& name) {
        std::scoped_lock lk{mutex};
        return mounts.erase(name) != 0;
    }

    /// True when `path` names one of our mounts ("rom:/..."); the caller passes other paths to the SDK.
    bool Handles(std::string_view path) {
        std::scoped_lock lk{mutex};
        const size_t colon = path.find(':');
        return colon != std::string_view::npos && colon != 0 &&
               mounts.contains(path.substr(0, colon));
    }

    uint32_t OpenFile(std::string_view path, int mode, uint64_t* out_handle) {
        std::scoped_lock lk{mutex};
        std::string rel;
        const std::shared_ptr<Tree> tree = Find(path, rel);
        if (!tree) return ResultPathNotFound;
        if (mode & ~7) return ResultInvalidOpenMode;
        if (mode & 6) return ResultUnsupportedOperation; // write / append on read-only content
        if (files.size() + dirs.size() >= max_open || next_handle == 0x0000FFFFFFFFFFFFull) return ResultTooManyOpenFiles;
        const int64_t id = tree->OpenFile(rel);
        if (id < 0) return ResultPathNotFound;
        const uint64_t h = HandleTag | ++next_handle;
        files[h] = {tree, id};
        *out_handle = h;
        return ResultSuccess;
    }

    void CloseFile(uint64_t handle) {
        std::scoped_lock lk{mutex};
        if (auto it = files.find(handle); it != files.end()) {
            it->second.tree->CloseFile(it->second.id);
            files.erase(it);
        }
    }

    uint32_t GetFileSize(uint64_t handle, int64_t* out) {
        std::scoped_lock lk{mutex};
        const auto it = files.find(handle);
        if (it == files.end()) return ResultUnsupportedOperation;
        *out = static_cast<int64_t>(it->second.tree->FileSize(it->second.id));
        return ResultSuccess;
    }

    /// ReadFile with a read-size result: reads what is there (0 at the end); an offset past the end is out of range.
    uint32_t ReadFile(uint64_t handle, int64_t offset, void* out, uint64_t size, uint64_t* out_read) {
        File f;
        {
            std::scoped_lock lk{mutex};
            const auto it = files.find(handle);
            if (it == files.end()) return ResultUnsupportedOperation;
            f = it->second;
        }
        const uint64_t file_size = f.tree->FileSize(f.id);
        if (offset < 0 || static_cast<uint64_t>(offset) > file_size) return ResultOutOfRange;
        const uint64_t want = std::min<uint64_t>(size, file_size - static_cast<uint64_t>(offset));
        *out_read = want ? f.tree->ReadFile(f.id, static_cast<uint64_t>(offset), out, want) : 0;
        return ResultSuccess;
    }

    /// ReadFile without a read-size result: the whole range must be in the file.
    uint32_t ReadFileExact(uint64_t handle, int64_t offset, void* out, uint64_t size) {
        uint64_t read = 0;
        if (const uint32_t r = ReadFile(handle, offset, out, size, &read); r != ResultSuccess) return r;
        return read == size ? ResultSuccess : ResultOutOfRange;
    }

    /// GetEntryType: 0 = directory, 1 = file.
    uint32_t GetEntryType(std::string_view path, int* out_type) {
        std::scoped_lock lk{mutex};
        std::string rel;
        const std::shared_ptr<Tree> tree = Find(path, rel);
        if (!tree) return ResultPathNotFound;
        if (tree->IsDirectory(rel)) {
            *out_type = 0;
            return ResultSuccess;
        }
        const int64_t id = tree->OpenFile(rel);
        if (id < 0) return ResultPathNotFound;
        tree->CloseFile(id);
        *out_type = 1;
        return ResultSuccess;
    }

    /// OpenDirectory: mode bit 0 = directories, bit 1 = files.
    uint32_t OpenDirectory(std::string_view path, int mode, uint64_t* out_handle) {
        std::scoped_lock lk{mutex};
        std::string rel;
        const std::shared_ptr<Tree> tree = Find(path, rel);
        if (!tree) return ResultPathNotFound;
        if ((mode & 3) == 0 || (mode & ~0x80000003)) return ResultInvalidOpenMode;
        if (files.size() + dirs.size() >= max_open || next_handle == 0x0000FFFFFFFFFFFFull) return ResultTooManyOpenFiles;
        Dir d;
        // Ask the tree only for requested types, preserving order without a
        // second array or names and sizes for entries that will be discarded.
        if (!tree->List(rel, (mode & 1) != 0, (mode & 2) != 0, d.entries)) return ResultPathNotFound;
        const uint64_t h = HandleTag | ++next_handle;
        dirs[h] = std::move(d);
        *out_handle = h;
        return ResultSuccess;
    }

    /// ReadDirectory: up to `max` entries into `out` (EntrySize bytes each); `*out_count` = how many (0 when all were read).
    uint32_t ReadDirectory(uint64_t handle, uint8_t* out, int64_t max, int64_t* out_count) {
        std::scoped_lock lk{mutex};
        const auto it = dirs.find(handle);
        if (it == dirs.end()) return ResultUnsupportedOperation;
        Dir& d = it->second;
        int64_t n = 0;
        while (n < max && d.next < d.entries.size()) {
            const auto& e = d.entries[d.next++];
            uint8_t* p = out + static_cast<size_t>(n) * EntrySize;
            std::memset(p, 0, EntrySize);
            std::memcpy(p, e.name.data(), std::min(e.name.size(), EntryNameMax));
            p[0x304] = e.directory ? 0 : 1;
            const int64_t size = e.directory ? 0 : static_cast<int64_t>(e.size);
            std::memcpy(p + 0x308, &size, sizeof(size));
            ++n;
        }
        *out_count = n;
        return ResultSuccess;
    }

    void CloseDirectory(uint64_t handle) {
        std::scoped_lock lk{mutex};
        dirs.erase(handle);
    }

    size_t OpenCount() {
        std::scoped_lock lk{mutex};
        return files.size() + dirs.size();
    }

    size_t Capacity() const { return max_open; }

    /// "rom:/a//b/./c/../d" -> mount "rom", path "a/b/d". False when there is no "<name>:" prefix.
    static bool Split(std::string_view path, std::string* mount, std::string* rel) {
        const size_t colon = path.find(':');
        if (colon == std::string_view::npos || colon == 0) return false;
        auto normalized = Normalize(path.substr(colon + 1));
        mount->assign(path.substr(0, colon));
        *rel = std::move(normalized);
        return true;
    }

private:
    struct File {
        std::shared_ptr<Tree> tree;
        int64_t id = -1;
    };
    struct Dir {
        std::vector<Tree::Entry> entries;
        size_t next = 0;
    };

    static std::string Normalize(std::string_view rest) {
        // Use the output itself as the stack of surviving components.
        std::string rel;
        while (!rest.empty()) {
            const size_t slash = rest.find_first_of("/\\");
            const auto part = rest.substr(0, slash);
            rest = slash == std::string_view::npos ? std::string_view{} : rest.substr(slash + 1);
            if (part.empty() || part == ".") continue;
            if (part == "..") {
                const size_t parent = rel.rfind('/');
                rel.resize(parent != std::string::npos ? parent : 0);
                continue;
            }
            if (!rel.empty()) rel.push_back('/');
            rel.append(part);
        }
        return rel;
    }

    std::shared_ptr<Tree> Find(std::string_view path, std::string& rel) {
        const size_t colon = path.find(':');
        if (colon == std::string_view::npos || colon == 0) return nullptr;
        const auto it = mounts.find(path.substr(0, colon));
        if (it == mounts.end()) return nullptr;
        rel = Normalize(path.substr(colon + 1));
        return it->second;
    }

    const size_t max_open;
    std::mutex mutex;
    std::map<std::string, std::shared_ptr<Tree>, std::less<>> mounts;
    std::map<uint64_t, File> files;
    std::map<uint64_t, Dir> dirs;
    uint64_t next_handle = 0;
};

} // namespace KartRuntime
