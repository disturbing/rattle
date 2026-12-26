#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""check_shim.py EXE: a program that starts threads keeps `rbx`, `rbp`, `rdi`, `rsi`, `r12` to `r15` and `xmm6` to
`xmm15` for Windows in its thread start shim.

Microsoft's convention has a thread's start routine keep these registers (and Rattle's code changes them), but no test
can see a lost one: Windows does not use them after the routine returns, and the shim is not a symbol that a program
can call (it is inside `spawn`, and Rattle has neither inline assembly nor, among the functions that a program may
import, one that makes memory executable). So this reads the bytes. The shim stores the ten vector registers one after the other, as `vmovups [rsp + n], xmmN`
(VEX, 32-bit offset), and loads them back the same way, and the eight others as `mov [rsp + 192 + 8 * n], register`
and its load. All must be in the file, once each, in a frame of 264 bytes that it takes and gives back.

It also reads how much stack `spawn` has Windows commit for a size, and computes it for sizes around each MiB: Windows must have two
pages left to reserve below the commit, for its guards (see `backend/windows/src/routines.rt`).

check_shim.py --stack EXE prints how much of each stack is kept below the program's limit, and the least size of a spawned thread."""
import re
import sys


def moves(opcode):
    out = b""
    for index in range(6, 16):
        prefix = 0xF8 if index < 8 else 0x78
        operand = 0x80 | ((index & 7) << 3) | 0x04
        out += bytes([0xC5, prefix, opcode, operand, 0x24]) + (32 + 16 * (index - 6)).to_bytes(4, "little")
    return out


def general(opcode, register, index):
    """`mov [rsp + 192 + 8 * index], register` (opcode 0x89) or the load of it (0x8B), as the assembler writes it."""
    rex = 0x48 | (4 if register >= 8 else 0)
    return bytes([rex, opcode, 0x80 | ((register & 7) << 3) | 4, 0x24]) + (192 + 8 * index).to_bytes(4, "little")


# The registers that Microsoft's convention has a callee keep, as numbers: rbx, rbp, rdi, rsi, r12 to r15.
KEPT = [("rbx", 3), ("rbp", 5), ("rdi", 7), ("rsi", 6), ("r12", 12), ("r13", 13), ("r14", 14), ("r15", 15)]
FRAME = (264).to_bytes(4, "little")

MIB, PAGE = 1 << 20, 4096
HEADER_RESERVE = 8 * MIB
NUMBER = rb"(.{4})"
# mov rax, 2^47; cmp rdx, rax; cmova rdx, rax; mov eax, LEAST; cmp rdx, rax; cmovb rdx, rax; lea rax, [rdx + N]; and rax, N;
# sub rax, N; cmp rdx, N; cmova rdx, rax
SIZE = (re.escape(b"\x48\xb8" + (1 << 47).to_bytes(8, "little") + b"\x48\x3b\xd0\x48\x0f\x47\xd0") + rb"\xb8" + NUMBER
        + re.escape(b"\x48\x3b\xd0\x48\x0f\x42\xd0") + rb"\x48\x8d\x82" + NUMBER + rb"\x48\x81\xe0" + NUMBER
        + rb"\x48\x81\xe8" + NUMBER + rb"\x48\x81\xfa" + NUMBER + re.escape(b"\x48\x0f\x47\xd0"))
# lea r15, [rbx + ROOM] of the start, and lea r15, [rax + ROOM] of a thread's
ROOMS = [rb"\x4c\x8d\xbb" + NUMBER, rb"\x4c\x8d\xb8" + NUMBER]


def one(pattern, data, what):
    found = re.findall(pattern, data, re.DOTALL)
    if len(found) != 1:
        raise SystemExit(f"FAIL {sys.argv[-1]}: {what} is {len(found)} times in the file (expected 1)")
    numbers = found[0] if isinstance(found[0], tuple) else found
    return [int.from_bytes(number, "little", signed=True) for number in numbers]


def commit(size, numbers):
    """What `spawn` gives to `CreateThread` for `size`."""
    least, add, mask, less, most = numbers
    size = max(min(size, 1 << 47), least)
    return ((size + add) & mask) - less if size > most else size


def reserved(size):
    """What Windows reserves for a commit of `size` bytes."""
    size = -(-size // PAGE) * PAGE
    return HEADER_RESERVE if size < HEADER_RESERVE else -(-size // MIB) * MIB


data = open(sys.argv[-1], "rb").read()
numbers = one(SIZE, data, "the size of a thread's stack")
if sys.argv[1] == "--stack":
    rooms = [one(pattern, data, "a stack's limit")[0] for pattern in ROOMS]
    if rooms[0] != rooms[1]:
        raise SystemExit(f"FAIL {sys.argv[-1]}: the first thread keeps {rooms[0]} bytes and a spawned one {rooms[1]}")
    print(rooms[0], numbers[0])
    sys.exit(0)
asked = {0, 1, 1 << 46} | {mib * MIB + pages * PAGE + byte for mib in range(1, 40) for pages in range(-3, 4) for byte in (-1, 0, 1)}
for size in sorted(asked):
    given = commit(size, numbers)
    pages = -(-given // PAGE) * PAGE
    if given < size or given > size + MIB + 2 * PAGE and size > numbers[0] or reserved(given) - pages < 2 * PAGE:
        raise SystemExit(f"FAIL {sys.argv[1]}: for a stack of {size} bytes, {given} are committed and {reserved(given)} reserved")
for size in (1 << 47, (1 << 64) - 1):
    if commit(size, numbers) < 1 << 47:
        raise SystemExit(f"FAIL {sys.argv[1]}: a stack of {size} bytes is not refused")
print(f"OK   {sys.argv[1]}: each size of a thread's stack leaves Windows two pages for its guards")
for name, opcode in (("store", 0x11), ("load", 0x10)):
    found = data.count(moves(opcode))
    if found != 1:
        print(f"FAIL {sys.argv[1]}: the thread shim has {found} runs of ten {name}s of xmm6 to xmm15 (expected 1)")
        sys.exit(1)
for index, (name, register) in enumerate(KEPT):
    for what, opcode in (("stores", 0x89), ("loads", 0x8B)):
        found = data.count(general(opcode, register, index))
        if found != 1:
            print(f"FAIL {sys.argv[1]}: the thread shim {what} {name} {found} times (expected 1)")
            sys.exit(1)
for what, prefix in (("takes", b"\x48\x81\xec"), ("gives back", b"\x48\x81\xc4")):
    if data.count(prefix + FRAME) != 1:
        print(f"FAIL {sys.argv[1]}: the thread shim does not have one frame of 264 bytes that it {what}")
        sys.exit(1)
print(f"OK   {sys.argv[1]}: the thread shim stores and loads xmm6 to xmm15, rbx, rbp, rdi, rsi and r12 to r15")
