#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Proves the standard library natively, without Bazel, as `prove_crate` in bazel/proofs.bzl does.

    prove_library.py --rattle build/rattle --interfaces LIB OUT [CRATE]...

For each crate, OUT gets its contracts and its theorem, which the proofs of programs read, and the result of its
typing step. LIB has the crates' .rti and .rtc files. The options are read from each crate's BUILD.bazel.
"""
from pathlib import Path
import argparse
import subprocess
import sys
import time

import prove_macos

RATTLE = Path(__file__).resolve().parents[2]
CRATES = ("core", "os", "access", "global", "alloc", "heap", "std")


class Rules(dict):
    """The names in a BUILD.bazel. Every rule but those given is for Bazel alone, such as a test."""

    def __missing__(self, name):
        return lambda *_, **__: []


def attributes(crate):
    """What the crate gives to rattle_library."""
    found = []
    rules = Rules(rattle_library=lambda **given: found.append(given))
    exec((RATTLE / "library" / crate / "BUILD.bazel").read_text(), {"__builtins__": {}}, rules)
    known = {"name", "large", "needs_type_depth", "sliced", "unproved", "uses_core", "deps", "const_eval",
             "weak_contracts"}  # The last is for the `questions` step alone.
    if len(found) != 1 or set(found[0]) - known:
        sys.exit(f"library/{crate}/BUILD.bazel has something that this script doesn't know")
    return found[0]


def dependencies(crate):
    given = [it.rpartition("/")[2] for it in attributes(crate).get("deps", [])]
    return ([] if crate == "core" else ["core"]) + given


def antt_files(folder, *globs):
    return sorted({it for pattern in globs for it in folder.glob(pattern) if it.is_file()})


def prove(rattle, crate, interfaces, out, logic, target):
    given, deps = attributes(crate), dependencies(crate)
    folder = RATTLE / "library" / crate
    sliced = ["--sliced"] if given.get("sliced") else []
    depth = ["--max-type-depth", str(given["needs_type_depth"])] if "needs_type_depth" in given else []

    def step(name, output, *words):
        start = time.monotonic()
        subprocess.run([str(it) for it in (rattle, name, "--target", target, "--crate-name", crate, "--output", out / output, *logic, *words)],
                       cwd=RATTLE, check=True)
        print(f"[library] {crate} {name}: {time.monotonic() - start:.0f}s", flush=True)

    below = []
    for dep in deps:
        below += ["--interface", interfaces / f"{dep}.rti"]
        if given.get("const_eval"):
            below += ["--codegen-interface", interfaces / f"{dep}.rtc"]
        below += ["--contracts", out / f"{dep}.contracts"]
    root = ["--untracked", folder / "src/lib.rt"]

    specs = [("Lemmas/" if it.relative_to(folder).parts[0] == "lemmas" else "", it) for it in
             antt_files(folder, "specs/**/*.antt", "lemmas/**/*.antt")]
    words = []
    for prefix, file in specs:
        words += ["--antt", f"{prefix}{Path(*file.relative_to(folder).parts[1:])}={file}"]
    for file in antt_files(folder, "proofs/Impls.antt", "proofs/Impls/**/*.antt"):
        words += ["--antt", f"../{file.relative_to(folder)}={file}"]
    step("contracts", f"{crate}.contracts", "--library-crates", ",".join([*deps, crate]), *depth, *below, *words, *root)

    words = [word for module in given.get("unproved", []) for word in ("--unproved-module", module)]
    for file in antt_files(folder, "proofs/**/*.antt"):
        words += ["--antt", f"{file.relative_to(folder / 'proofs')}={file}"]
    step("theorem", f"{crate}.theorem", "--library-crates", crate, *depth, *below,
         "--contracts", out / f"{crate}.contracts", *words, *sliced, *root)

    every = []
    for dep in deps:
        every += ["--contracts", out / f"{dep}.contracts"]
    step("typing", f"{crate}.typing", "--library-crates", crate, *every, out / f"{crate}.theorem", *sliced)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rattle", type=Path, default=RATTLE.parent / "build/rattle")
    parser.add_argument("--interfaces", type=Path, required=True)
    parser.add_argument("--target", default="arm64-macos", help="what the interfaces were made for (default: %(default)s)")
    parser.add_argument("--logic-cache", type=Path, default=RATTLE.parent / "build/logic-cache")
    parser.add_argument("-j", "--threads", type=int, default=4)
    parser.add_argument("out", type=Path)
    parser.add_argument("crates", nargs="*", default=CRATES)
    given = parser.parse_args()
    rattle, out = given.rattle.resolve(), given.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    hashes, checked, libraries = prove_macos.ensure_checked_logic(rattle, given.logic_cache.resolve(), given.threads)
    logic = ["--checked-logic", checked, "--logic-hashes", hashes, "--threads", given.threads]
    for name, folder in libraries:
        logic += ["--logic", f"{name}={folder}"]
    for crate in given.crates:
        prove(rattle, crate, given.interfaces.resolve(), out, logic, given.target)


if __name__ == "__main__":
    main()
