#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Checks that PROOF.md lists every function of `codegen` under its file, and no other, and that each AnTT module that
it names is there. It doesn't check that the functions are the same: `compare.py` tests that, on programs."""

import os
import re
import sys

here = os.path.dirname(os.path.abspath(__file__))
wasm = os.path.dirname(here)
rattle = os.path.normpath(os.path.join(wasm, "..", "..", ".."))
source = os.path.join(wasm, "codegen", "src")
libraries = {
    "WasmBackend": os.path.join(wasm, "backend", "src"),
    "Wasm": os.path.join(wasm, "model", "src"),
    "RattleMini": os.path.join(rattle, "bootstrap", "backend", "src"),
}

listed, wrong, at = {}, [], None
with open(os.path.join(wasm, "PROOF.md"), encoding="utf-8") as file:
    for line in file:
        if found := re.match(r"- \[[ x]\] \*\*`([\w/]+\.rt)`\*\*$", line):
            at = listed.setdefault(found[1], set())
        elif at is not None and (found := re.match(r"  - as in `(\w+)\.([\w.]+)`: (.*)", line)):
            path = os.path.join(libraries[found[1]], *found[2].split(".")) + ".antt"
            with open(path, encoding="utf-8") as module:
                text = module.read()
            for name in re.findall(r"`(\w+)`", found[3]):
                at.add(name)
                if not re.search(rf"^\s*(?:\w+ )*{name}\b.*:", text, re.M):
                    wrong.append(f"{found[1]}.{found[2]} has no `{name}`")
        elif at is not None and (found := re.match(r"  - otherwise: (.*)", line)):
            at.update(re.findall(r"(?:^|; )`(\w+)` \(", found[1]))

for folder, _, names in os.walk(source):
    for name in names:
        path = os.path.join(folder, name)
        with open(path, encoding="utf-8") as file:
            own = set(re.findall(r"^\s*(?:pub(?:\(\w+\))? )?(?:const )?fn (\w+)", file.read(), re.M))
        key = os.path.relpath(path, source).replace(os.sep, "/")
        wrong += [f"PROOF.md lacks `{it}` of {key}" for it in sorted(own - listed.get(key, set()))]
        wrong += [f"{key} has no `{it}`, which PROOF.md lists" for it in sorted(listed.pop(key, set()) - own)]
wrong += [f"there is no {key}, which PROOF.md lists" for key in listed]
if wrong:
    sys.exit("\n".join(wrong))
