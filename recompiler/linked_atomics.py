# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare linked scalar atomics against a single-cell reference, one native step at a time."""
import ctypes as C
from inspect_image import require


def form(w):
    op = {0x085f7c00:'LDXR', 0x085ffc00:'LDAXR',
          0x08dffc00:'LDAR', 0x089ffc00:'STLR'}.get(w & 0x3ffffc00)
    if not op:
        op = {0x08007c00:'STXR', 0x0800fc00:'STLXR'}.get(w & 0x3fe0fc00)
    if op:
        rt, rn, rs = w & 31, (w >> 5) & 31, (w >> 16) & 31
        if op in ('STXR','STLXR') and rs != 31 and (rs == rt or rs == rn):
            raise ValueError('constrained-unpredictable store-exclusive encoding')
        return op, 1 << (w >> 30), rt, rn, rs
    if w & 0xfffff0ff == 0xd503305f:
        return 'CLREX', 0, 31, 31, 31
    if w & 0xfffff0ff == 0xd50330bf and (w >> 8) & 3:
        return 'DMB', 0, 31, 31, 31
    return None


class Probe(C.Structure):
    _fields_ = [('address', C.c_uint64), ('value', C.c_uint64),
                ('mode', C.c_uint), ('operation', C.c_uint),
                ('width', C.c_uint), ('calls', C.c_uint)]


def check(run, state, fault_type, pc, word):
    fields = form(word)
    if not fields:
        return 0
    op, width, rt, rn, rs = fields
    tag = {'LDXR': 8, 'LDAXR': 8, 'STXR': 9, 'STLXR': 9,
           'LDAR': 10, 'STLR': 11, 'CLREX': 12, 'DMB': 0}[op]
    modes = (0, 1, 2) if tag == 9 else (0, 2) if width else (0,)
    address = 0x20000 if width else 0
    initial = 0xfedcba9876543210
    mask = (1 << (8 * width)) - 1
    for mode in modes:
        ctx = state(pc)
        for index in range(32):
            ctx.x[index] = 0x91abcdef12345678 + index * 0x111111111111111
        if width:
            ctx.x[rn] = address
        expected = type(ctx).from_buffer_copy(ctx)
        expected.chain_budget = 0
        value = initial
        if mode == 2:
            expected.halted = 5
        else:
            expected.pc += 4
            if tag in (8, 10) and rt != 31:
                expected.x[rt] = initial & mask
            if tag in (9, 11) and mode == 0:
                value = 0 if rt == 31 else ctx.x[rt] & mask
            if tag == 9 and rs != 31:
                expected.x[rs] = mode
        fault = fault_type()
        probe = Probe(0, initial, mode, 0, 0, 0)
        status = run(C.byref(ctx), C.byref(fault), C.byref(probe))
        require(status == (2 if mode == 2 else 0) and bytes(ctx) == bytes(expected),
                f'linked {op} register or retirement mismatch, mode {mode}')
        require((probe.calls, probe.operation, probe.address, probe.width, probe.value) ==
                (int(bool(tag)), tag, address, width, value), f'linked {op} callback mismatch')
        if mode == 2:
            require((fault.kind, fault.op, fault.pc, fault.word, fault.address) ==
                    (2, tag, pc, word, address), f'linked {op} permission fault mismatch')
    return len(modes)
