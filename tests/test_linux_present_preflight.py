#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Test display endpoint diagnostics without opening a real connection."""
import hashlib
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from test_linux_headless_present import require_wayland_socket, sha256_file


class PresentPreflightTests(unittest.TestCase):
    def test_relative_display_requires_runtime(self):
        for env in ({}, {"XDG_RUNTIME_DIR": "relative"}):
            with self.subTest(env=env), self.assertRaisesRegex(ValueError, "set XDG_RUNTIME_DIR"):
                require_wayland_socket(env)

    def test_missing_socket_reports_cause(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError, "cannot stat"):
                require_wayland_socket({"XDG_RUNTIME_DIR": folder})

    def test_regular_file_is_not_socket(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "wayland-0")
            path.touch()
            with self.assertRaisesRegex(ValueError, "not a Unix socket"):
                require_wayland_socket({"WAYLAND_DISPLAY": str(path)})

    def test_default_display_and_absolute_override(self):
        with patch.object(Path, "stat") as file_stat:
            file_stat.return_value.st_mode = stat.S_IFSOCK | 0o600
            self.assertEqual(require_wayland_socket({"XDG_RUNTIME_DIR": "/run/user/1000"}),
                             Path("/run/user/1000/wayland-0"))
            self.assertEqual(require_wayland_socket({"WAYLAND_DISPLAY": "/tmp/custom"}),
                             Path("/tmp/custom"))

    def test_engine_digest(self):
        payload = bytes(range(256)) * 5000
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "engine")
            path.write_bytes(payload)
            self.assertEqual(sha256_file(path), hashlib.sha256(payload).hexdigest())


if __name__ == "__main__":
    unittest.main()
