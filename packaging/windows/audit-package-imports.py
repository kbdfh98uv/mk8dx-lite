#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Inventory static PE DLL imports of an unpacked Windows package; never run its binaries."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

# Candidates, not guarantees: exports, OS builds, runtime and drivers vary.
SYSTEM = set("""
advapi32 bcrypt cabinet cfgmgr32 comctl32 comdlg32 crypt32 cryptbase
d3d11 d3d12 dcomp dbghelp dhcpcsvc dinput8 dnsapi dwmapi dxgi dxguid
gdi32 imm32 iphlpapi kernel32 kernelbase mpr msimg32 msvcrt ncrypt netapi32
normaliz ntdll ole32 oleacc oleaut32 powrprof propsys psapi rpcrt4 sechost
secur32 setupapi shell32 shlwapi user32 userenv uxtheme version
winhttp wininet winmm winspool wintrust ws2_32 wtsapi32
""".split())
FORMAT = re.compile(r"\bfile format (\S+)\s*$", re.MULTILINE)
IMPORT = re.compile(r"^[ \t]*DLL Name:[ \t]*(\S+)[ \t]*\r?$", re.MULTILINE)
DELAY = re.compile(r"^Entry d\s+([a-fA-F0-9]+)\s+([a-fA-F0-9]+)\s+Delay Import", re.MULTILINE)
STATIC_TABLE = re.compile(r"^Entry 1\s+([a-fA-F0-9]+)\s+([a-fA-F0-9]+)\s+Import Directory", re.MULTILINE)


EMPTY_IMPORT = re.compile(
    r"^\s*[0-9a-fA-F]+\s+(?:0{8}\s+){4}0{8}\s*$", re.MULTILINE,
)


# Binutils 2.44 prints separate ordinal and hint columns; older GNU
# versions emit just a single numeric column for named imports.
IMPORT_TABLE = re.compile(r"^The Import Tables .*?$", re.MULTILINE)
STATIC_END = re.compile(r"^(?:The |PE File |Sections:)", re.MULTILINE)
SYMBOL_MODERN = re.compile(r"^\s+[0-9a-fA-F]+\s+(\d+|<none>)\s+(\d+|<none>)\s+(\S+)(?:\s+.*)?$")
SYMBOL_CLASSIC = re.compile(r"^\s+[0-9a-fA-F]+\s+\d+\s+(\S+)$")


def static_import_symbols(output):
    """Return static DLL names mapped to member records (None if unparsed)."""
    section = IMPORT_TABLE.search(output)
    if not section:
        return {}
    end = STATIC_END.search(output, section.end())
    block = output[section.end():end.start() if end else len(output)]
    descriptors = list(IMPORT.finditer(block))
    members = {}
    for i, match in enumerate(descriptors):
        finish = descriptors[i + 1].start() if i + 1 < len(descriptors) else len(block)
        lines = block[match.end():finish].lstrip("\r\n").splitlines()
        name = match[1].casefold()
        entries = []
        known = False
        for line in lines:
            if not line.strip():
                break
            if "Member-Name" in line and ("Hint" in line or "Ordinal" in line):
                known = True
                continue
            if not known:
                continue
            modern = SYMBOL_MODERN.fullmatch(line)
            classic = SYMBOL_CLASSIC.fullmatch(line)
            if modern and modern[1] != "<none>" and modern[2] == modern[3] == "<none>":
                key = ("ordinal", int(modern[1]))
            elif modern and modern[1] == "<none>" and modern[2] != "<none>" and modern[3] != "<none>":
                key = ("name", modern[3])
            elif classic and classic[1] != "<none>":
                key = ("name", classic[1])
            else:
                known = False
                break
            entries.append(key)
        existing = members.get(name, [])
        members[name] = sorted(set(existing + entries)) if known and entries and existing is not None else None
    return members


def inspect(objdump, path):
    proc = subprocess.run(
        [objdump, "-p", str(path)], capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=30, check=False,
        env={**os.environ, "LC_ALL": "C"},
    )
    fmt, table = FORMAT.search(proc.stdout), STATIC_TABLE.search(proc.stdout)
    if proc.returncode or not fmt or not fmt[1].startswith("pei-") or not table:
        raise ValueError("objdump could not read this PE image")
    imports = static_import_symbols(proc.stdout)
    if int(table[1], 16) and not imports and not EMPTY_IMPORT.search(proc.stdout):
        raise ValueError("static import table exists but objdump did not list its imports")
    delay = DELAY.search(proc.stdout)
    return fmt[1], imports, None if not delay else bool(int(delay[1], 16))


def inventory(root, objdump):
    names = {}
    for path in sorted(root.rglob("*")):
        if (path.suffix.lower() not in (".dll", ".exe") or path.is_symlink()
                or not path.is_file() or not path.resolve().is_relative_to(root)):
            continue
        rel = path.relative_to(root)
        # The MinGW sysroot contains compiler-only inputs, not shipped host executables.
        if (rel.parts[0].casefold() == "toolchain"
                and tuple(part.casefold() for part in rel.parts[1:2]) != ("bin",)):
            continue
        names[rel] = path
    if not names:
        raise ValueError("no EXE or DLL files found in package")
    by_name = {}
    for rel in names:
        if rel.suffix.lower() == ".dll":
            by_name.setdefault(rel.name.casefold(), []).append(rel)
    images, problems = [], []
    for rel, path in names.items():
        name = rel.as_posix()
        try:
            fmt, imports, delay = inspect(objdump, path)
        except (ValueError, subprocess.TimeoutExpired) as exc:
            problems.append({"path": name, "issue": str(exc)})
            continue
        if fmt != "pei-x86-64":
            problems.append({"path": name, "issue": "expected x64 PE image"})
        entries = []
        for dll, symbols in sorted(imports.items()):
            candidates = by_name.get(dll, [])
            if candidates:
                kind = ("same-directory" if any(p.parent == rel.parent for p in candidates)
                        else "elsewhere-in-package")
            elif dll.startswith(("api-ms-win-", "ext-ms-win-")):
                kind = "windows-api-set"
            elif dll.endswith(".dll") and dll[:-4] in SYSTEM:
                kind = "windows-system-candidate"
            elif dll == "vulkan-1.dll":
                kind = "external-vulkan-loader"
            else:
                kind = "unclassified-external"
            entries.append({"name": dll, "kind": kind,
                            "packaged_paths": [p.as_posix() for p in candidates],
                            "static_symbols": None if symbols is None else [dict([x]) for x in symbols]})
        images.append({"path": name, "format": fmt,
                       "delay_import_directory_present": delay, "imports": entries})
    return {"images": images, "problems": problems}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, help="unpacked package directory")
    parser.add_argument("--objdump", default="objdump", help="GNU objdump with PE support")
    args = parser.parse_args()
    root = args.package.resolve()
    if not root.is_dir():
        parser.error("package is not a directory")
    try:
        report = inventory(root, args.objdump)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 1 if report["problems"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
