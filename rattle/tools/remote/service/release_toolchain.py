#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""release_toolchain.py UNPACKED FOLDER: makes a toolchain folder of a release's unpacked archives.

UNPACKED has the archive for x86-64 Linux and the one of its proofs in the same folder. It moves only what a proof reads,
which leaves out more than half: the library's own theorems, its compiled code and the other systems' files.
"""
import json
from pathlib import Path
import shutil
import sys

from toolchain import Toolchain

CRATES = ["core", "os", "access", "global", "alloc", "heap", "std"]
READ = ["core", "access", "alloc", "os", "std"]


def main():
    (release,), folder = Path(sys.argv[1]).glob("rattle-*-x86_64-linux"), Path(sys.argv[2])
    (folder / "std").mkdir(parents=True)

    def move(source, name):
        shutil.move(release / source, folder / name)

    move("bin/rattle", "rattle")
    move("logic.hashes", "hashes")
    move("checked", "checked")
    move("logic", "logic")
    for crate in CRATES:
        for end in ("contracts", "contracts.below", "contracts.layouts", "contracts.records"):
            move(f"proofs/{crate}.{end}", f"std/{crate}.{end}")
    for crate in READ:
        for end in ("rti", "rtc"):
            move(f"lib/x86_64-linux/{crate}.{end}", f"std/{crate}.{end}")
    for name in ("LICENSE", "NOTICE", "notices", "BUILD-INFO"):
        move(name, name)
    names = [line.split(" ", 1)[0] for line in (folder / "hashes").read_text().splitlines()]
    it = {"rattle": "rattle", "hashes": "hashes", "checked": "checked", "logic": [[name, f"logic/{name}"] for name in names]}
    it |= {"std": "std", "all": CRATES, "read": READ}
    (folder / "toolchain.json").write_text(json.dumps(it, indent=1))
    digest = Toolchain(folder / "toolchain.json").digest()
    (folder / "DIGEST").write_text(digest + "\n")
    print(digest)


if __name__ == "__main__":
    main()
