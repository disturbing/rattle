#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Checks where ARM64 code keeps the registers that it saves, without running it.

    check_frames.py COMPILER [WORD]...

COMPILER may run on any system, and the words before it can say how, such as `docker exec NAME /bin/rattle`. It builds a
program for each ARM64 system, and no two pairs of registers that a function stores one after the other below its frame
pointer may overlap. In a compiler that was itself miscompiled, each offset was -8, so the programs crashed.
"""
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

RATTLE = Path(__file__).resolve().parents[2]
CRATES = {"core": "", "os": ",core", "global": ",core", "access": ",core,os", "alloc": ",core,global",
          "heap": ",core,os,access,alloc", "std": ",core,os,access,heap,global,alloc"}
FRAME_POINTER = 29


def pairs(code):
    """Gives each run of `stp` or `ldp` with 64-bit registers and an offset from the frame pointer, as its offsets."""
    run, kind = [], None
    for word, in struct.iter_unpack("<I", code[:len(code) & ~3]):
        now = word & 0xFFC00000
        if now in (0xA9000000, 0xA9400000) and word >> 5 & 31 == FRAME_POINTER:
            if now != kind:
                yield run
                run, kind = [], now
            offset = word >> 15 & 127
            run.append(offset - 128 if offset >= 64 else offset)
        elif run:
            yield run
            run, kind = [], None
    yield run


def check(file):
    """Ends the script if two pairs overlap. An offset counts words of 8 bytes, and a pair takes two of them."""
    longest = 0
    for run in pairs(file.read_bytes()):
        words = [word for offset in run for word in (offset, offset + 1)]
        if len(set(words)) != len(words):
            sys.exit(f"{file.name}: pairs of saved registers overlap, at the offsets {[8 * it for it in run]}")
        longest = max(longest, len(run))
    if longest < 3:
        sys.exit(f"{file.name}: no function saves three pairs of registers, so this checked nothing")


def check_frames(compiler, folder, *options):
    for target in ("arm64-macos", "aarch64-linux"):
        binary = Path(folder, f"frames.{target}")
        subprocess.run([*compiler, "build", "--unproved", "--target", target, *options, "--crate-name", "app",
                        "--output", binary, "--library-crates", ",".join(CRATES),
                        *(f"{name}={RATTLE}/library/{name}/src/lib.rt{uses}" for name, uses in CRATES.items()),
                        f"app={RATTLE}/tests/programs/hello/src/main.rt,core,std"], check=True)
        check(binary)
        print(" ".join(("frames", target, *options, "OK")), flush=True)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    with tempfile.TemporaryDirectory() as temp:
        check_frames(sys.argv[1:], temp)
