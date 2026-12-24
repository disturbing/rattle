#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
"""Joins a program that calls C into one static ARM64 file, and runs it on Linux with no other file there.

    RATTLE=build/rattle python3 -B rattle/bootstrap/linux-arm64/tests/run_static_test.py

Docker is only the test bench: `DOCKER_IMAGE` needs gcc and is for `linux/arm64`. Joining needs Rust's
`aarch64-unknown-linux-musl` library in antt's toolchain.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent))
import static_image  # noqa: E402

REPO = TESTS.parents[3]
RATTLE_DIR = REPO / "rattle"
SUITE = RATTLE_DIR / "bootstrap/macos/tests/linux_arm64_dynamic"
IMAGE = os.environ.get(
    "DOCKER_IMAGE", "rust:1-slim@sha256:bdf548b9314415469f081d13981d641e7720fb716ca288af2006993cdf8fd819"
)
LIBRARIES = {
    "core": "", "os": "core", "global": "core", "access": "core,os", "alloc": "core,global",
    "heap": "core,os,access,alloc", "std": "core,os,access,heap,global,alloc",
}


def in_docker(folder: Path, script: str) -> str:
    command = ["docker", "run", "--rm", "--platform", "linux/arm64", "--cpus", "2", "--memory", "4g"]
    command += ["-v", f"{SUITE}:/src:ro", "-v", f"{folder}:/out", IMAGE, "sh", "-euc", script]
    return subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True).stdout


def build(compiler: str, output: Path, main: Path, *options: str) -> None:
    crates = [f"{name}=library/{name}/src/lib.rt" + (f",{deps}" if deps else "") for name, deps in LIBRARIES.items()]
    subprocess.run(
        [compiler, "build", "--unproved", "--target", "aarch64-linux", "--threads", "4", *options, "--crate-name", "app"]
        + ["--output", str(output), "--library-crates", "core,os,access,heap,global,alloc,std", *crates, f"app={main},core,os,std"],
        cwd=RATTLE_DIR,
        check=True,
    )


def expect_refusal(file: bytes, words: str) -> None:
    try:
        static_image.Program(file)
    except static_image.Refused as refusal:
        assert words in str(refusal), refusal
        return
    raise AssertionError(f"accepted a program although {words}")


def main() -> None:
    compiler = str(Path(os.environ.get("RATTLE", REPO / "build/rattle")).resolve())
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name).resolve()
        build(compiler, folder / "hello", RATTLE_DIR / "tests/programs/hello/src/main.rt")
        build(compiler, folder / "dynamic", SUITE / "src/main.rt", "--image", "$ORIGIN/libdyn_test.so")
        in_docker(folder, "gcc -c -O2 -Wall -Wextra -o /out/test.o /src/libdyn_test.c; ar rcs /out/libdyn_test.a /out/test.o")
        static_image.join(folder / "dynamic", folder / "static", folder / "work", ["-L", name, "-lstatic=dyn_test"])

        # In an empty root there is no libc, dynamic linker or /proc to lean on.
        ran = in_docker(
            folder,
            "mkdir /empty; cp /out/static /empty/static;"
            "for i in 1 2 3 4 5 6 7 8; do RATTLE_DYN_ENV=dynamic_ok chroot /empty /static dynarg; done",
        )
        assert ran.count("SUITES PASSED OK!") == 8, ran

        whole = (folder / "dynamic").read_bytes()
        program = static_image.Program(whole)
        table = program.relocation_table + 24 * program.relocations
        expect_refusal((folder / "hello").read_bytes(), "static already")
        expect_refusal(whole[: program.writable[0]], "cut off")
        expect_refusal(b"MZ" + whole[2:], "not a 64-bit ELF")
        expect_refusal(whole[:18] + b"\x3e" + whole[19:], "not position-independent code for ARM64")
        expect_refusal(whole[:table] + b"\0" * 8 + whole[table + 8 :], "outside the data")
        expect_refusal(whole[: table + 8] + b"\x05" + whole[table + 9 :], "unknown kind")
    print("PASS: one static file calls C, starts threads and keeps its arguments, in an empty root")


if __name__ == "__main__":
    main()
