#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Runs a static `rattle` in a container image that has no file at all, so it can need none.

    run_empty_image_test.py [--threads N] COMPILER

COMPILER is a static ARM64 Linux `rattle`. Each step is a container of its own, with no network:
  - `--help`;
  - `build` of the standard library and a program from source, for the default target, and that program;
  - `logic`, then `theorem` and `verdict` of a program with a true contract, and that program;
  - `theorem` of the same program with a false contract, which has to fail and to write no file.

Docker gives a container /proc, /sys and /dev, and mounts the sources, the inputs and a folder for the output. The steps
for proofs need /proc, by which antt tells its own build. Docker is only for the test: the image is made here from
nothing, and nothing is downloaded. A verdict for ARM64 is about the program's MIR, not about its machine code.
"""
from pathlib import Path
import argparse
import io
import os
import subprocess
import sys
import tarfile
import tempfile
import time

RATTLE_DIR = Path(__file__).resolve().parents[3]
REPO_DIR = RATTLE_DIR.parent
sys.path.insert(0, str(RATTLE_DIR / "bootstrap/macos"))
import generate_sources  # noqa: E402
import prove_macos  # noqa: E402

IMAGE = "rattle-empty-image-test:arm64"
LIBRARY = {
    "core": "", "os": ",core", "access": ",core,os", "global": ",core", "alloc": ",core,global",
    "heap": ",core,access,os", "std": ",core,access,alloc,global,heap,os",
}
HELLO = """
use std::collections::HashMap;
fn main() {
    let mut counts: HashMap<String, u32> = HashMap::new();
    for word in "a b a c b a".split(' ') {
        *counts.entry(word.to_string()).or_insert(0) += 1;
    }
    println!("{} words, {} times a, {:.3}, {}", counts.len(), counts["a"], 2.0f64.sqrt(), std::env::consts::ARCH);
}
"""
SAID = "3 words, 3 times a, 1.414, aarch64\n"
PROGRAM = """#![total]

fn add_checked(a: u8, b: u8) -> u8
    requires { a + b < 256 }
    ensures { result ≡ a + b }
{
    a + b
}

fn main() -> u8
    ensures { result ≡ RESULT }
{
    add_checked(19, 23)
}
"""
GOALS = ("add_checked-overflow_add-result", "add_checked-returns", "main-add_checked-requires", "main-returns")


def proofs_of(crate):
    lines = ["from RattleGenerated.Prelude use ThisTarget", "mod proofs ⦃this_target : ThisTarget⦄ where", ""]
    lines += [f"from Rattle.{crate}.crate.needs use {', '.join(goal + '-goal' for goal in GOALS)}", ""]
    for goal in GOALS:
        lines += [f"pub {goal} {{𝓁}} : {goal}-goal {{𝓁}}", f"{goal} known = grind_qf", ""]
    return "\n".join(lines)


def make_image():
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as tar:
        folder = tarfile.TarInfo("out")
        folder.type, folder.mode = tarfile.DIRTYPE, 0o755
        tar.addfile(folder)
    subprocess.run(["docker", "import", "--platform", "linux/arm64", "-", IMAGE], input=data.getvalue(), check=True,
                   stdout=subprocess.DEVNULL)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("compiler", type=Path)
    given = parser.parse_args()
    threads = ["--threads", str(given.threads)]

    with tempfile.TemporaryDirectory(dir=REPO_DIR / "build" if (REPO_DIR / "build").is_dir() else None) as temp:
        inputs, out = Path(temp, "inputs"), Path(temp, "out")
        for folder in (inputs, out, out / "checked"):
            folder.mkdir()

        def run(name, *words, program="/rattle", status=0):
            start = time.monotonic()
            done = subprocess.run(
                ["docker", "run", "--rm", "--pull", "never", "--platform", "linux/arm64", "--network", "none"]
                # On Linux, root would own what it writes, and nobody else could delete that.
                + ["--user", f"{os.getuid()}:{os.getgid()}"]
                + ["--cpus", str(given.threads), "-v", f"{given.compiler.resolve()}:/rattle:ro"]
                + ["-v", f"{RATTLE_DIR.resolve()}:/src/rattle:ro", "-v", f"{REPO_DIR.resolve() / 'antt'}:/src/antt:ro"]
                + ["-v", f"{REPO_DIR.resolve() / 'x86-model'}:/src/x86-model:ro"]
                + ["-v", f"{inputs}:/in:ro", "-v", f"{out}:/out", IMAGE, program, *words],
                capture_output=True, text=True)
            print(f"{name}: exit {done.returncode}, {time.monotonic() - start:.1f} s", flush=True)
            if done.returncode != status:
                sys.exit(f"FAILED: {name} has to end with {status}\n{done.stdout}{done.stderr}")
            return done.stdout, done.stderr

        make_image()
        try:
            if not run("help", "--help")[0].startswith("usage: rattle"):
                sys.exit("FAILED: --help printed something else")

            (inputs / "hello.rt").write_text(HELLO, encoding="utf-8")
            crates = [f"{name}=/src/rattle/library/{name}/src/lib.rt{deps}" for name, deps in LIBRARY.items()]
            run("build", "build", "--unproved", *threads, "--library-crates", ",".join(LIBRARY), "--crate-name", "hello",
                "--output", "/out/hello", *crates, "hello=/in/hello.rt,core,os,std")
            said = run("the program", program="/out/hello")[0]
            if said != SAID:
                sys.exit(f"FAILED: the program printed {said!r}")

            libraries = prove_macos.collect_logic_libraries()
            (inputs / "logic.hashes").write_text(
                "".join(generate_sources.hash_library(name, folder) for name, folder in libraries), encoding="utf-8")
            logic = ["--logic-hashes", "/in/logic.hashes", *threads]
            for name, folder in libraries:
                logic += ["--logic", f"{name}=/src/rattle/{folder.relative_to(RATTLE_DIR)}"]
            run("logic", "logic", "--crate-name", "checked_linux_logic", "--output", "/out/checked", *logic)
            logic += ["--checked-logic", "/out/checked"]

            for crate, result, status in (("true_demo", 42, 0), ("false_demo", 43, 1)):
                (inputs / f"{crate}.rt").write_text(PROGRAM.replace("RESULT", str(result)), encoding="utf-8")
                (inputs / f"{crate}.antt").write_text(proofs_of(crate), encoding="utf-8")
                errors = run(f"theorem of {crate}", "theorem", "--crate-name", crate, "--output", f"/out/{crate}.theorem",
                             *logic, "--antt", f"Lib.antt=/in/{crate}.antt", "--untracked", f"/in/{crate}.rt", status=status)[1]
                if status and ("the goal does not follow" not in errors or (out / f"{crate}.theorem").exists()):
                    sys.exit(f"FAILED: the false contract failed for another reason, or left a theorem\n{errors}")
            run("verdict", "verdict", "--crate-name", "true_demo", "--target", "aarch64-linux", "--output", "/out/demo",
                *logic, "/out/true_demo.theorem")
            run("the proved program", program="/out/demo", status=42)
        finally:
            subprocess.run(["docker", "image", "rm", IMAGE], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("PASS: the compiler builds, proves and refuses in an image with no files")


if __name__ == "__main__":
    main()
