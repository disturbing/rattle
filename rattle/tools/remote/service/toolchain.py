#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""toolchain.py FILE: prints the digest of a toolchain, which goes into the settings of all fronts and workers.

FILE is JSON: `rattle` (the compiler), `loads` (libraries that it loads, if any but the system's), `hashes`, `checked` and `logic` (the logic's list of hashes, its checked folder and
its libraries, as [name, folder]), `std` (a folder with the library's .rti, .rtc and .contracts), `all` (the library's
crates in order), `read` (those that a crate may name), `env` (settings of the compiler's process, if any) and `commit`
(what the compiler was built from). Paths are from FILE's folder. The digest covers the content of
all of them, but for `env` and `commit`, and no path, so it is the same on each machine.
"""
import hashlib
import json
from pathlib import Path
import sys


class Toolchain:
    def __init__(self, path):
        path = Path(path).resolve()
        it = json.loads(path.read_text())
        at = lambda name: (path.parent / name).resolve()
        self.rattle, self.hashes, self.checked, self.std = (at(it[name]) for name in ("rattle", "hashes", "checked", "std"))
        self.loads = [at(name) for name in it.get("loads", [])]
        self.env, self.commit = it.get("env", {}), it.get("commit")
        self.logic, self.all, self.read = [(name, at(folder)) for name, folder in it["logic"]], it["all"], it["read"]

    def files(self):
        yield "rattle", self.rattle
        for file in self.loads:
            yield f"loads/{file.name}", file
        yield "hashes", self.hashes
        for name, folder in [("checked", self.checked)] + [(f"logic/{name}", folder) for name, folder in self.logic]:
            for file in sorted(folder.rglob("*")):
                # What a link leads to could change, and the sandbox hides it.
                if file.is_symlink():
                    raise SystemExit(f"{file} is a link. A toolchain has to be a folder of plain files, such as collect.py makes")
                if file.is_file():
                    yield f"{name}/{file.relative_to(folder)}", file
        for name in self.all:
            # The compiler reads the last three by itself, beside the first.
            for end in ("contracts", "contracts.below", "contracts.layouts", "contracts.records"):
                yield f"std/{name}.{end}", self.std / f"{name}.{end}"
        for name in self.read:
            for end in ("rti", "rtc"):
                yield f"std/{name}.{end}", self.std / f"{name}.{end}"

    def compiler(self):
        """What a checkout can pin."""
        with self.rattle.open("rb") as data:
            return {"commit": self.commit, "sha256": hashlib.file_digest(data, "sha256").hexdigest()}

    def digest(self):
        whole = hashlib.sha256(json.dumps([[name for name, _ in self.logic], self.all, self.read]).encode())
        for name, file in self.files():
            with file.open("rb") as data:
                whole.update(f"\n{name} {hashlib.file_digest(data, 'sha256').hexdigest()}".encode())
        return whole.hexdigest()


if __name__ == "__main__":
    print(Toolchain(sys.argv[1]).digest())
