# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from aarch64 import decode
from certify_engine_reservations import ALIGNMENT, program, verify

REPORT = """
  0x10000 main
  static blocks executed : 12
  static -> JIT          : 0 (0 lookup miss, 0 unimplemented opcode)
  JIT -> static          : 0
  unresolved import traps: 0
  blocks per transition  : no transitions - fully static
"""
EVENT = "SE1 guest process exception: thread=2 pc=0x1000c word=0x0 kind=0 op=7 address=0x0"


class EngineReservationTests(unittest.TestCase):
    def test_guest_control_flow(self):
        words, success = program()
        self.assertEqual(words[success // 4:], [0, 1])
        self.assertLess(len(words) * 4, 0x1000)
        for i, word in enumerate(words[2:-2], 2):
            self.assertNotEqual(decode(word, i * 4).op, 'UNSUPPORTED')
            if word >> 24 in (0x34, 0x35, 0x54):
                self.assertEqual(i + ((word >> 5) & 0x7ffff), len(words) - 1)

    def test_fault_identity(self):
        for word, op in ALIGNMENT:
            self.assertEqual(decode(word, 12).op, ('LDAXR', 'STLXR', 'LDAR', 'STLR')[op - 8])
            line = EVENT.split('word=')[0] + f'word={word:#x} kind=3 op={op} address=0x12061'
            self.assertEqual(verify(REPORT, line, 12, word, op), 12)
            for bad in (EVENT, line + '0', line.replace('kind=3', 'kind=1'), line + '\n' + line):
                with self.assertRaises(RuntimeError):
                    verify(REPORT, bad, 12, word, op)

    def test_fail_closed(self):
        self.assertEqual(verify(REPORT, EVENT, 12), 12)
        for bad in (REPORT * 2, REPORT.replace('12', '0'), REPORT.replace(': 0', ': 1'),
                    REPORT.replace('0 lookup', '1 lookup'), REPORT.replace('0 unimplemented', '1 unimplemented'),
                    REPORT + 'threads killed with no JIT fallback: 1\n'):
            with self.assertRaises(RuntimeError):
                verify(bad, EVENT, 12)
