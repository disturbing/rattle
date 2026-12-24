#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Builds the compiler for Intel Macs. No theorem covers it, and every link here is --unproved.

    build_rattle_intel.py cross --compiler FILE OUT       # on a Mac with Apple silicon, or on x86-64 Linux
    build_rattle_intel.py facade --shims OUT/antt.shims OUT                     # on an Intel Mac
    build_rattle_intel.py self-host --compiler OUT/rattle [--dylib FILE] OUT2   # on an Intel Mac

`cross` has FILE, a compiler of this tree, build the program `link_macos` for the system that it runs on, compile the
compiler for Intel Macs, and link that. OUT gets `rattle` and `antt.shims`. `facade` has Cargo make the library that
`rattle` needs beside it, AnTT with those shims. `self-host` builds the compiler twice, first with the given one and
then with the result, and the two have to be equal. An Intel Mac's compiler links for its own system.

A crate's `x86_64-macos.deps` names what only its files for this target use. The code is the baseline's, as in
../../bootstrap.sh, and needs a processor with AVX2.
"""
from pathlib import Path
import argparse
import platform
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_rattle as br  # noqa: E402
import generate_sources as gs  # noqa: E402

TARGET = "x86_64-macos"
IMAGE = "@loader_path/libantt_facade.dylib"
OBJECT = ("object", "--baseline")


def link(linker, target, crates, folder, name, image=None):
    output = folder / name
    words = [linker, "link", "--unproved", "--target", target, "--library-crates", br.LIBRARY_CRATES, "--crate-name", name]
    words += ["--image", image] if image else []
    words += ["--output", output, *(folder / f"{br.crate_name(it)}.object" for it in crates)]
    subprocess.run([str(it) for it in words], check=True, cwd=br.RATTLE_DIR)
    output.chmod(0o755)
    print(f"[link] {output}: {output.stat().st_size:,} bytes, sha256 {br.sha256_file(output)}", flush=True)
    return output


def build_linker(compiler, folder, jobs):
    """`link_macos` for this machine. A compiler that isn't an Intel Mac's refuses the link, and names that program."""
    if platform.system() == "Darwin":
        crates = br.compile_graph(compiler, "compiler/cli/link_macos", folder, jobs=jobs)
        return br.link_stage(compiler, folder, crates, "link_macos", folder / "link_macos")
    crates = br.compile_graph(compiler, "compiler/cli/link_macos", folder, jobs=jobs, target="x86_64-linux", code=OBJECT)
    return link(compiler, "x86_64-linux", crates, folder, "link_macos")


def build_stage(compiler, linker, folder, jobs):
    crates = br.compile_graph(compiler, "compiler/cli/rattle", folder, jobs=jobs, target=TARGET, code=OBJECT)
    br.run_step(compiler, folder, "compiler/antt", "shims", [str(gs.crate_root("compiler/antt"))],
                gs.deps_of("compiler/antt", TARGET), TARGET).replace(folder / "antt.shims")
    return link(linker, TARGET, crates, folder, "rattle", IMAGE)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = parser.add_subparsers(dest="step", required=True)
    for name in ("cross", "facade", "self-host"):
        step = steps.add_parser(name)
        if name == "facade":
            step.add_argument("--shims", required=True, type=Path)
        else:
            step.add_argument("--compiler", required=True, type=Path)
            step.add_argument("--antt", type=Path, help="writes the three generated crates with it first")
            step.add_argument("--jobs", type=int, default=4)
        if name == "self-host":
            step.add_argument("--dylib", type=Path, help="AnTT's library, if the shims are those that it was made from")
        step.add_argument("output", type=Path)
    given = parser.parse_args()
    output = given.output.resolve()
    output.mkdir(parents=True, exist_ok=True)

    if given.step == "facade":
        br.build_facade_dylib(given.shims.resolve(), output / "libantt_facade.dylib")
        return
    if given.antt:
        antt = given.antt.resolve()
        gs.generate_table_listings(antt)
        gs.generate_logic_hashes()
        gs.generate_source_hash()
    compiler = given.compiler.resolve()
    if given.step == "cross":
        linker = build_linker(compiler, output / "linker", given.jobs)
        rattle = build_stage(compiler, linker, output / "objects", given.jobs)
    else:
        first = build_stage(compiler, compiler, output / "stage1", given.jobs)
        library = output / "stage1/libantt_facade.dylib"
        if given.dylib:
            shutil.copyfile(given.dylib, library)
        else:
            br.build_facade_dylib(output / "stage1/antt.shims", library)
        rattle = build_stage(first, first, output / "stage2", given.jobs)
        if br.sha256_file(first) != br.sha256_file(rattle):
            sys.exit("the two stages differ")
        print("the two stages are equal", flush=True)
        shutil.copyfile(library, output / library.name)
    shutil.copyfile(rattle, output / "rattle")
    (output / "rattle").chmod(0o755)
    shutil.copyfile(rattle.parent / "antt.shims", output / "antt.shims")


if __name__ == "__main__":
    main()
