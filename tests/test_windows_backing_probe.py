# SPDX-License-Identifier: GPL-3.0-or-later
import ctypes as C
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

SCRIPT = Path(__file__).resolve().parents[1] / "packaging/windows/probe-backing-memory.py"
spec = importlib.util.spec_from_file_location("backing_probe", SCRIPT)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class MockWindows:
    def __init__(self, fail_at="", unshared=False):
        self.fail_at, self.unshared = fail_at, unshared
        self.state, self.calls = {}, []
        self.next = 0x10000
        self.data = SimpleNamespace(value=0)
        self.closed = False

    def get_process(self):
        return -1

    def create(self, file, security, flags, high, low, name):
        assert file == probe.INVALID_HANDLE_VALUE and not security and not name
        assert flags == probe.PAGE_READWRITE | probe.SEC_COMMIT
        assert high == 0 and low == probe.SIZE
        return 2

    def reserve(self, process, address, size, flags, protection, ext, count):
        assert process == -1 and address is None and size == probe.SIZE
        assert flags == probe.MEM_RESERVE | probe.MEM_RESERVE_PLACEHOLDER
        assert protection == probe.PAGE_NOACCESS and ext is None and count == 0
        self.calls.append(("reserve",))
        if self.fail_at == "reserve-second" and self.state:
            return None
        result = self.next
        self.next += 0x10000
        self.state[result] = "placeholder"
        return result

    def map(self, section, process, address, offset, size, flags, protection, ext, count):
        assert section == 2 and process == -1 and offset == 0 and size == probe.SIZE
        assert flags == probe.MEM_REPLACE_PLACEHOLDER and protection == probe.PAGE_READWRITE
        assert self.state[address] == "placeholder" and ext is None and count == 0
        self.calls.append(("map", address))
        if self.fail_at == "map-second" and address == 0x20000:
            return None
        self.state[address] = "mapped"
        return address

    def unmap(self, process, address, flags):
        assert process == -1 and self.state[address] == "mapped"
        self.calls.append(("unmap", address, flags))
        if flags == probe.MEM_PRESERVE_PLACEHOLDER:
            if self.fail_at == "preserve":
                return 0
            self.state[address] = "placeholder"
        elif flags == 0:
            del self.state[address]
        return 1

    def free(self, address, size, flags):
        assert size == 0 and flags == probe.MEM_RELEASE and self.state[address] == "placeholder"
        self.calls.append(("free", address))
        del self.state[address]
        return 1

    def close(self, section):
        assert section == 2 and not self.state
        self.closed = True
        return self.fail_at != "close"

    def at(self, address):
        assert self.state[address] == "mapped"
        return SimpleNamespace(value=0) if self.unshared and address == 0x20000 else self.data

    def run(self):
        probe.probe({
            "GetCurrentProcess": self.get_process, "CreateFileMappingW": self.create,
            "VirtualAlloc2": self.reserve, "MapViewOfFile3": self.map,
            "UnmapViewOfFile2": self.unmap, "VirtualFree": self.free, "CloseHandle": self.close,
        }, self.at, lambda: 8)


class ProbeTests(unittest.TestCase):
    def test_remaps_same_placeholder_and_releases_views(self):
        fake = MockWindows()
        fake.run()
        self.assertTrue(fake.closed)
        self.assertEqual([c for c in fake.calls if c[0] == "map"],
                         [("map", 0x10000), ("map", 0x20000), ("map", 0x20000)])
        self.assertIn(("unmap", 0x20000, probe.MEM_PRESERVE_PLACEHOLDER), fake.calls)

    def test_failed_steps_reclaim_each_kind_of_allocation(self):
        for fail, name in (("reserve-second", "VirtualAlloc2"), ("map-second", "MapViewOfFile3"),
                           ("preserve", "UnmapViewOfFile2"), ("close", "CloseHandle")):
            with self.subTest(fail=fail):
                fake = MockWindows(fail)
                with self.assertRaisesRegex(probe.ProbeFailure, name + " failed"):
                    fake.run()
                self.assertFalse(fake.state)
                self.assertTrue(fake.closed)

    def test_views_that_do_not_share_writes_are_rejected(self):
        fake = MockWindows(unshared=True)
        with self.assertRaisesRegex(probe.ProbeFailure, "does not observe writes"):
            fake.run()
        self.assertTrue(fake.closed)

    def test_missing_api_is_reported_before_probe(self):
        kernel = SimpleNamespace(**{name: Mock() for name in (
            "GetCurrentProcess", "CreateFileMappingW", "VirtualFree", "CloseHandle",
        )})
        base = SimpleNamespace(VirtualAlloc2=Mock(), MapViewOfFile3=Mock())
        with self.assertRaisesRegex(probe.ProbeFailure, "missing Windows API: UnmapViewOfFile2"):
            probe.bind(kernel, base)
        kernel.CreateFileMappingW.assert_not_called()


@unittest.skipUnless(sys.platform == "win32" and C.sizeof(C.c_void_p) == 8, "64-bit Windows only")
class LiveWindowsTest(unittest.TestCase):
    def test_windows_identical_backing(self):
        kernel = C.WinDLL("kernel32.dll", use_last_error=True)
        base = C.WinDLL("kernelbase.dll", use_last_error=True)
        probe.probe(probe.bind(kernel, base), C.c_uint32.from_address, C.get_last_error)


if __name__ == "__main__":
    unittest.main()
