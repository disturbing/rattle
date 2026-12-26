#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Gives false choices of homes and stubs (`Choice` in `backend/src/Bodies.antt`) to the AnTT backend.

    choices.py [--path plain|sunk|checked] [--main ID] [--depth N] [--memory SIZE] ANTT LISTING LAYOUT MODULE WORK

The arguments are those of `compare.py`, for a program that `portable/run.mjs` can run. Each choice below is made for
every function at once. The backend has to refuse the homes that `compiled_with` can't take, and compile the function
with none; and a module that it does give has to do what MODULE does, or overflow. That is what the theorem says of
every layout, so this only shows that the statement means what it seems to. `tools/plant-choices.sh` shows that the
proof needs the checks.
"""

import os
import re
import subprocess
import sys

import compare

CHOICE = re.compile(r"as_stub|with_homes \(((?:record \{[^}]*\} ∷ )*)\[\]\) (true|false)")
HOME = re.compile(r"depth = (\d+); index = (\d+); width = Bits(\d+); float = (true|false)")


def read_choices(layout):
    """For each function None, for a stub, or its homes, as [depth, index, bits, is a float], and `kept`."""
    found = []
    for it in CHOICE.finditer(layout[layout.index("; choices = "):]):
        homes = [[int(d), int(i), int(w), f == "true"] for d, i, w, f in HOME.findall(it[1] or "")]
        found.append(None if it[0] == "as_stub" else (homes, it[2] == "true"))
    return found


def text_of(choices):
    out = []
    for it in choices:
        if it is None:
            out.append("as_stub ∷ ")
            continue
        homes = "".join(f"record {{ depth = {d}; index = {i}; width = Bits{w}; float = {str(f).lower()} }} ∷ "
                        for d, i, w, f in it[0])
        out.append(f"with_homes ({homes}[]) {str(it[1]).lower()} ∷ ")
    return "".join(out) + "[]"


def numbered(homes):
    return [[d, 6 + at, w, f] for at, (d, _, w, f) in enumerate(homes)]


def part_of(homes):
    """The second byte of the widest home; or the whole one, if that is a byte."""
    depth, _, width, _ = max(homes, key=lambda it: it[2])
    return [depth - (width > 8), 0, 8, False]


# What no function can have: all get no home in a local.
REFUSED = {
    "a home twice, in two locals": lambda homes: numbered(homes + homes[:1]),
    "a home over part of another": lambda homes: numbered(homes + [part_of(homes)]),
    "a home far below the frame": lambda homes: [[homes[0][0] + 2 ** 20] + homes[0][1:]] + homes[1:],
    "a home where the return address is": lambda homes: [[8] + homes[0][1:]] + homes[1:],
    "the next home's local": lambda homes: [[d, i + 1, w, f] for d, i, w, f in homes],
    "a parameter": lambda homes: [[homes[0][0], 0] + homes[0][2:]] + homes[1:],
}

# What may be possible, though it is another choice than MODULE's.
OTHER = {
    "every second home": lambda homes, kept: (numbered(homes[::2]), kept),
    "the address kept, or not": lambda homes, kept: (homes, not kept),
    "floats as integers, and integers as floats": lambda homes, kept: ([[d, i, w, not f] for d, i, w, f in homes], kept),
    "homes of half the width": lambda homes, kept: ([[d, i, max(w // 2, 8), False] for d, i, w, f in homes], kept),
    "homes 8 bytes off": lambda homes, kept: ([[d + 8, i, w, f] for d, i, w, f in homes], kept),
}


def main():
    options = compare.arguments(__doc__)
    options.antt = os.path.abspath(options.antt)
    work = os.path.abspath(options.work)
    os.makedirs(os.path.join(work, "src"))
    compare.write_project(work)
    compare.write_modules(work, options)
    laid = os.path.join(work, "src", "Laid.antt")
    with open(laid, encoding="utf-8") as file:
        layout = file.read()
    own = read_choices(layout)
    with open(options.module, "rb") as file:
        module = file.read()
    count = sum(1 for it in own if it and it[0])
    if not count:
        sys.exit("error: no function has a home in a local")
    before = layout[:layout.index("; choices = ")]
    failed = []

    def made(choices):
        with open(laid, "w", encoding="utf-8") as file:
            file.write(f"{before}; choices = {text_of(choices)} }}\n")
        return compare.computed(work, options)

    def run(it):
        path = os.path.join(work, "module.wasm")
        with open(path, "wb") as file:
            file.write(it)
        done = subprocess.run(["node", os.path.join(compare.here, "..", "portable", "run.mjs"), path],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return done.stdout, done.stderr.decode().strip().split("\n")[-1]

    def expect(name, is_right, answer):
        print(f"{'ok' if is_right else 'WRONG'}: {name}: {answer}", flush=True)
        if not is_right:
            failed.append(name)

    expected = run(module)
    expect("MODULE's own choices", made(own) == module, f"{len(module)} bytes, {count} of {len(own)} functions with homes")
    expect("no choices", made([]) == module, "the backend's own, which are the same today")
    expect("choices for half of the functions", made(own[:len(own) // 2]) == module, "the same")

    frame = made([it and ([], False) for it in own])
    expect("every home in the frame", frame != module and run(frame) == expected, f"{len(frame)} bytes, runs the same")
    for name, change in REFUSED.items():
        it = made([it and ((change(it[0]), it[1]) if it[0] else ([], False)) for it in own])
        expect(name, it == frame, "refused: the same bytes as with every home in the frame")

    for name, change in OTHER.items():
        it = made([it and change(*it) for it in own])
        output, ending = run(it) if it else (b"", "no module")
        is_right = (output, ending) == expected
        if ending == "overflowed":
            is_right = expected[0].startswith(output)
        same = " the bytes of MODULE," if it == module else " the bytes with every home in the frame," if it == frame else ""
        expect(name, is_right or not it, f"{len(it)} bytes,{same} {ending}")

    stubs = made([None] * len(own))
    expect("every function a stub", run(stubs) == (b"", "overflowed"), f"{len(stubs)} bytes, overflowed, no output")
    stubs = made(own[:1] + [None] * (len(own) - 1))
    output, ending = run(stubs)
    expect("every function but main a stub", ending == "overflowed" and expected[0].startswith(output),
           f"{len(stubs)} bytes, {ending} after {len(output)} bytes of output")
    if failed:
        sys.exit("FAILED: " + "; ".join(failed))


main()
