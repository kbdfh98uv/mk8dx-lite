# SPDX-License-Identifier: GPL-3.0-or-later
import json
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

AUDIT = Path(__file__).resolve().parents[1] / "packaging/windows/audit-package-imports.py"


class PackageImportsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not all(shutil.which(tool) for tool in ("as", "ld", "objdump")):
            raise unittest.SkipTest("GNU binutils with PE support required")
        ld = subprocess.run(["ld", "-V"], capture_output=True, text=True, check=True)
        assembler = subprocess.run(["as", "--help"], capture_output=True, text=True, check=True)
        if "i386pep" not in ld.stdout or "--64" not in assembler.stdout:
            raise unittest.SkipTest("GNU x86 assembler and PE linker required")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.pkg = self.base / "package space"
        self.engine = self.pkg / "engine"
        self.engine.mkdir(parents=True)
        (self.base / "lib.s").write_text(".text\n.globl exported\nexported: ret\n")
        (self.base / "app.s").write_text(".text\n.globl start\nstart: jmp exported\n")
        (self.base / "exports.def").write_text("EXPORTS\n exported\n")
        self.run_tool("as", "--64", "lib.s", "-o", "lib.o")
        self.run_tool("as", "--64", "app.s", "-o", "app.o")
        self.library = self.engine / "Fixture.DLL"
        self.link_library(self.library)
        self.app = self.engine / "game.EXE"
        self.link_app(self.app)

    def run_tool(self, *cmd):
        subprocess.run(cmd, cwd=self.base, check=True, capture_output=True)

    def link_library(self, path):
        self.run_tool("ld", "-m", "i386pep", "--dll", "-e", "exported",
                      "--out-implib", "fixture.a", "-o", path, "lib.o", "exports.def")

    def link_app(self, path):
        self.run_tool("ld", "-m", "i386pep", "-e", "start", "-o", path, "app.o", "fixture.a")

    def audit(self, rc=0):
        proc = subprocess.run([sys.executable, AUDIT, self.pkg], capture_output=True, text=True)
        self.assertEqual(proc.returncode, rc, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def test_case_insensitive_import_and_empty_import_directory(self):
        report = self.audit()
        files = {image["path"]: image for image in report["images"]}
        self.assertEqual(files["engine/Fixture.DLL"]["imports"], [])
        self.assertFalse(files["engine/game.EXE"]["delay_import_directory_present"])
        self.assertEqual(files["engine/game.EXE"]["imports"], [
            {"name": "fixture.dll", "kind": "same-directory",
             "packaged_paths": ["engine/Fixture.DLL"], "static_symbols": [{"name": "exported"}]}])
        self.assertEqual(report, self.audit())

    def test_real_ordinal_import_is_exact_or_explicitly_unavailable(self):
        (self.base / "exports.def").write_text("EXPORTS\n exported @17 NONAME\n")
        self.link_library(self.library)
        self.link_app(self.app)
        members = self.audit()["images"][1]["imports"][0]["static_symbols"]
        raw = subprocess.check_output(["objdump", "-p", self.app], text=True)
        if "Ordinal  Hint" in raw:
            self.assertEqual(members, [{"ordinal": 17}])
        else:
            self.assertIsNone(members)

    def test_old_objdump_names_unknown_rows_and_delay_boundary(self):
        spec = spec_from_file_location("audit_package_imports", AUDIT)
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        output = """The Import Tables (interpreted .idata section contents)
 DLL Name: KERNELBASE.dll
 vma: Hint/Ord Member-Name Bound-To
 6070 19 MapViewOfFile3

 DLL Name: Other.dll
 vma: Hint/Ord Member-Name Bound-To
 8080 0 NamedExport
 8088 unsupported member layout

The Delay Import Tables
 DLL Name: Other.dll
 vma: Hint/Ord Member-Name Bound-To
 8080 0 Later
"""
        expected = {"kernelbase.dll": [("name", "MapViewOfFile3")], "other.dll": None}
        self.assertEqual(module.static_import_symbols(output), expected)
        self.assertEqual(module.static_import_symbols(output.replace("\n", "\r\n")), expected)

    def test_elsewhere_then_external(self):
        tools = self.pkg / "tools"
        tools.mkdir()
        path = self.library.rename(tools / self.library.name)
        self.assertEqual(self.audit()["images"][0]["imports"][0]["kind"], "elsewhere-in-package")
        path.unlink()
        self.assertEqual(self.audit()["images"][0]["imports"][0]["kind"], "unclassified-external")

    def test_system_api_set_vulkan_and_msvc(self):
        for name, kind in (
            ("KERNEL32.dll", "windows-system-candidate"),
            ("api-ms-win-crt-runtime-l1-1-0.dll", "windows-api-set"),
            ("vulkan-1.dll", "external-vulkan-loader"),
            ("VCRUNTIME140.dll", "unclassified-external"),
        ):
            with self.subTest(name=name):
                dll = self.base / name
                self.link_library(dll)
                self.link_app(self.app)
                self.assertEqual(self.audit()["images"][1]["imports"][0]["kind"], kind)

    def test_x86_bad_and_excluded_sysroot(self):
        self.run_tool("as", "--32", "lib.s", "-o", "lib32.o")
        self.run_tool("ld", "-m", "i386pe", "-e", "exported", "-o", self.pkg / "old.exe",
                      "lib32.o")
        (self.pkg / "broken.dll").write_text("not a binary")
        sysroot = self.pkg / "toolchain" / "x86_64-w64-mingw32"
        sysroot.mkdir(parents=True)
        (sysroot / "excluded.dll").write_text("not inspected")
        self.assertEqual([p["path"] for p in self.audit(1)["problems"]], ["broken.dll", "old.exe"])

    def test_empty_package_and_missing_tool(self):
        self.library.unlink()
        self.app.unlink()
        runner = [sys.executable, AUDIT, self.pkg]
        self.assertEqual(subprocess.run(runner, capture_output=True).returncode, 2)
        self.link_app(self.app)
        self.assertEqual(subprocess.run(runner + ["--objdump", str(self.base / "absent")],
                                        capture_output=True).returncode, 2)


if __name__ == "__main__":
    unittest.main()
