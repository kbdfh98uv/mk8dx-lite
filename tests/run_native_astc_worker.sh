#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Usage: CPPFLAGS='-I/path/to/boost/include' bash tests/run_native_astc_worker.sh PINNED_SUYU_CHECKOUT [bench]
# The checkout must precede patch 0109. The script does not modify it.
set -euo pipefail
suyu="$(cd "${1:?supply the pinned Suyu checkout}" && pwd)"
root="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT
source_file=src/video_core/textures/astc.cpp
mkdir -p "$tmp/$(dirname "$source_file")"
cp "$suyu/$source_file" "$tmp/$source_file"
cp "$suyu/$source_file" "$tmp/base.cpp"
git -C "$tmp" apply --check "$root/patches/suyu/0109-batch-astc-decoder-rows.patch"
git -C "$tmp" apply "$root/patches/suyu/0109-batch-astc-decoder-rows.patch"
read -r -a inc <<< "${CPPFLAGS:-}"
read -r -a flags <<< "${CXXFLAGS:--O3}"
cmd=("${CXX:-c++}" -std=c++20 -pthread -I "$suyu/src" "${inc[@]}" "${flags[@]}")
"${cmd[@]}" -DDecompress=DecompressReference -c "$tmp/base.cpp" -o "$tmp/base.o"
"${cmd[@]}" -c "$tmp/$source_file" -o "$tmp/patched.o"
"${cmd[@]}" -UNDEBUG -Wall -Wextra -Werror "$root/tests/native_astc_worker_fixture.cpp" "$tmp/base.o" "$tmp/patched.o" -o "$tmp/astc-test"
"$tmp/astc-test" "${@:2}"
