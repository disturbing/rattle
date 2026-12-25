#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""narrow.py [--check]: writes the files `library/core/src/num/elementary/narrow/*.wasm32.rt`, or checks that they are up to date.

The functions of `f32` first compute an estimate in `f64`, and round it if its error can't matter. Else they do all the
work again with exact steps. WebAssembly has no `mul_add`, and the exact one in software takes most of an estimate's time.
So each file here is the one beside it with `a * b + c`, rounded twice, in place of `mul_add`. What the estimate gives
then has other last bits, and nothing proves that the test for its error still holds. `every_f32.sh` compares the results
for every `f32` instead. The `ensures` clauses are left out, since they say that a result is that of the exact steps.

A file from `third_party` is a link, and so is the one written from it: the text goes beside the original, with its license.

Two places differ:
- `exp.rt` has some steps on `f32`, whose exact `mul_add` is fast. They stay.
- `roots` in `trig.rt` nearly cancels, so it takes `(r - 1/2) * (r + 1/2)` for `r * r - 1/4`.
"""

import os
import re
import sys

here = os.path.dirname(os.path.abspath(__file__))
folder = os.path.normpath(os.path.join(here, *[".."] * 5, "library", "core", "src", "num", "elementary", "narrow"))
FILES = ["arc", "cube", "exp", "log", "octave", "power", "trig"]
NOTE = "// Written by compiler/backend/wasm/tests/native/narrow.py from {name}.rt. Change that one, and run it again.\n"

# In exp.rt, on `Narrow`, which is an `f32`.
KEPT = {
    "exp": [
        "rest.mul_add(slope, f32::from_bits(lack).or_nan())",
        "start.mul_add(growth, start)",
        "start.mul_add(growth - WIDTH, start)",
        "rest.mul_add(0.2402265, 0.6931472)",
    ]
}
ROOTS = """    r.low
        .mul_add(r.high + (r.high + r.low), r.high.mul_add(r.high, -0.25))
"""
NEW_ROOTS = """    // Near 1/2 the difference is exact, so the product loses nothing where the result is small.
    plain(r.low, r.high + (r.high + r.low), (r.high - 0.5) * (r.high + 0.5))
"""


def once(text, old, new):
    if text.count(old) != 1:
        sys.exit(f"error: `{old}` is there {text.count(old)} times, not once: look at what changed")
    return text.replace(old, new)


def receiver(text, end):
    """Where the expression starts that a method is called on: a path, or parentheses with what is before them."""
    at = end
    while True:
        while text[at - 1].isspace():
            at -= 1
        if text[at - 1] == ")":
            depth = 0
            while True:
                at -= 1
                depth += {")": 1, "(": -1}.get(text[at], 0)
                if depth == 0:
                    break
        while re.match(r"[\w:.]", text[at - 1]):
            at -= 1
        if text[at - 1] != ")":
            return at


def without_ensures(text):
    while found := re.search(r"\n +ensures[^{\n]*\{", text):
        end, depth = found.end(), 1
        while depth:
            depth += {"{": 1, "}": -1}.get(text[end], 0)
            end += 1
        text = text[: found.start()] + text[end:]
    return text


def twin(name, text):
    text = without_ensures(text)
    for index, kept in enumerate(KEPT.get(name, [])):
        text = once(text, kept, f"@{index}@")
    if name == "trig":
        text = once(text, ROOTS, NEW_ROOTS)
    while (end := text.find(".mul_add(")) >= 0:
        start = receiver(text, end)
        first = text[start:end].strip()
        text = text[:start] + f"plain({first}, " + text[end + len(".mul_add(") :].lstrip()
    for index, kept in enumerate(KEPT.get(name, [])):
        text = text.replace(f"@{index}@", kept)
    text = text.replace("\nuse crate::num::MaybeNan;\n", "\nuse crate::num::MaybeNan;\nuse crate::num::fused::plain;\n", 1)
    if "use crate::num::fused::plain;" not in text:
        sys.exit(f"error: {name}.rt has no line to put the import after")
    head, rest = text.split("\n\n", 1)
    return f"{head}\n\n{NOTE.format(name=name)}\n{rest}"


stale = []
for name in FILES:
    with open(os.path.join(folder, f"{name}.rt"), encoding="utf-8") as file:
        wanted = twin(name, file.read())
    original = os.path.join(folder, f"{name}.rt")
    path = os.path.join(os.path.dirname(os.path.realpath(original)), f"{name}.wasm32.rt")
    link = os.path.join(folder, f"{name}.wasm32.rt")
    target = os.readlink(original).removesuffix(".rt") + ".wasm32.rt" if os.path.islink(original) else None
    if "--check" in sys.argv:
        found = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
        linked = os.readlink(link) if os.path.islink(link) else None
        if found != wanted or linked != target:
            stale.append(f"{name}.wasm32.rt")
    else:
        if target and not os.path.islink(link):
            os.symlink(target, link)
        with open(path, "w", encoding="utf-8") as file:
            file.write(wanted)
if stale:
    sys.exit(f"error: {', '.join(stale)} not up to date: run {os.path.relpath(__file__)}")
