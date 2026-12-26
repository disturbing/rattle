#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""same.py BEFORE AFTER: compares the files of two folders, with both compilers' source hashes as zeros.

Each file's header has the hash of the compiler that wrote it. This tree's own hash is also a constant in it, which both
compilers compile. So both hashes go, in both folders."""

import re
import sys
from pathlib import Path


def files(folder):
    named = {it.name: it.read_bytes() for it in Path(folder).iterdir() if it.is_file()}
    own = {m[0] for name in named if name.endswith(".interface") and (m := re.search(rb"[0-9a-f]{16}", named[name][:64]))}
    if len(own) != 1:
        sys.exit(f"error: {folder} has {len(own)} source hashes in its interfaces, and not one")
    print(f"{folder}: {len(named)} files by the compiler {min(own).decode()}")
    return named, own


(before, first), (after, second) = files(sys.argv[1]), files(sys.argv[2])
if len(before) < 200:
    sys.exit(f"error: only {len(before)} files, so this compares too little")


def plain(data):
    for own in first | second:
        data = data.replace(own, b"0" * 16)
    return data


every = before.keys() | after.keys()
other = sorted(it for it in every if it not in before or it not in after or plain(before[it]) != plain(after[it]))
print(f"{len(every) - len(other)} files are the same, {len(other)} differ: {' '.join(other[:40])}")
sys.exit(bool(other))
