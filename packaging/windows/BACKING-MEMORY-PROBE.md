# Check Windows backing memory without a game build

From the repository, on the Windows PC being checked:

```powershell
py packaging/windows/probe-backing-memory.py
```

This needs 64-bit Python and no administrator privileges, driver, build,
game files or downloads by the script. It allocates one 64 KiB anonymous
section and two views in its **own** process, verifies that both views share
writes, and checks that Windows can preserve the second placeholder and map
a new view there. It prints one JSON result with the failing API/Windows
error where applicable. Exit 0 is pass, 1 is failure and 2 is not run.

A pass establishes only that this Windows installation supports this small
mapping operation. It says nothing about a full-sized arena, launcher,
Vulkan, startup or gameplay. Use it before the engine build/boot checks in
[Windows low-spec bring-up](../../docs/WINDOWS_LOW_SPEC_COMPATIBILITY.md).
See Microsoft's [placeholder mapping](https://learn.microsoft.com/windows/win32/api/memoryapi/nf-memoryapi-mapviewoffile3)
and [unmapping](https://learn.microsoft.com/windows/win32/api/memoryapi/nf-memoryapi-unmapviewoffile2)
documentation for the underlying behavior.
