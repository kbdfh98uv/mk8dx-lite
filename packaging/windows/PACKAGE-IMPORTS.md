# Check a Windows package before trying to launch it

After assembling a package, run this on the unpacked **trusted build output**.
It needs Python 3.9 or later and GNU objdump with PE support, but does not need a
Windows installation, GPU, or game data. It never launches the package.

```sh
python3 packaging/windows/audit-package-imports.py /path/to/package > windows-imports.json
```

This inventories the EXEs and DLLs for the launcher, tools, engine, plug-ins,
and the compiler executables in `toolchain/bin`. Each DLL entry lists named
imports and ordinals in `static_symbols` when GNU objdump exposes them. An
unrecognized member table is `null`, not an empty or verified symbol list.
This helps flag an actual imported API for OS-specific follow-up rather than
assuming that a familiar DLL name is enough. It excludes the compiler
sysroot. An x86 image in this x64 package or a file that cannot be inspected
produces a nonzero exit code. Keep the report with the exact build revision.

A successful engine job in the manual Windows workflow also runs this audit on
its `windows-engine` artifact in Ubuntu. Download the separate
`windows-engine-imports` artifact for the JSON and its exact commit/run stamp.
The host-only check does not build or audit an engine. The automated report
covers the staged engine and exporter, not the complete launcher package.
Architecture and inspection errors fail the audit; dependency classifications
are informational until checked on a clean Windows installation.

For each image, check **elsewhere-in-package** and **unclassified-external**
imports first. The first means the DLL exists in another directory, not that
Windows can find it. The second includes any MSVC redistributable DLLs not
shipped alongside the image. Windows API-set names and known system-DLL
candidates are not proof that the functions exist on a given Windows build.
An external Vulkan loader still needs a working graphics driver.

This is an inventory of ordinary static DLL imports, not a loader simulation.
It flags whether a delay-import directory is present but does not resolve
its imports, forwarded exports, or names loaded at runtime. Follow up with a
launch on a clean Windows installation for each OS/build you intend to claim.
See [Windows DLL search order](https://learn.microsoft.com/en-us/windows/win32/dlls/dynamic-link-library-search-order).
