#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""build_dump.py RATTLE OUTPUT [OPTION...]: builds tests/dump, which `all.sh` needs, with a compiler of this tree.

The program for the host is unproved: only a test uses it. OPTION goes to `rattle build`, such as `--target arm64-macos`.
The generated sources have to be there (bootstrap/macos/generate_sources.py, on every host).
"""

import os
import subprocess
import sys

here = os.path.dirname(os.path.abspath(__file__))
rattle = os.path.normpath(os.path.join(here, "..", "..", "..", ".."))
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(rattle, "bootstrap", "macos"))
import generate_sources  # noqa: E402

compiler, output, *options = sys.argv[1:]


def name(crate):
    return crate.replace(":", "/").rsplit("/", 1)[-1]


listed = []
for crate in generate_sources.all_crates("compiler/backend/wasm/tests/dump"):
    needs = [name(it) for it in generate_sources.deps_of(crate)]
    listed.append(",".join([f"{name(crate)}={generate_sources.crate_root(crate)}", *needs]))
sys.exit(subprocess.call([
    os.path.abspath(compiler), "build", "--unproved", "--threads", str(os.cpu_count()), *options,
    "--library-crates", "core,os,access,heap,global,alloc,std", "--crate-name", "dump",
    "--output", os.path.abspath(output), *listed,
], cwd=rattle))
