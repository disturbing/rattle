#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""release_toolchain.py NAME FOLDER [DOWNLOADS]: makes the toolchain folder of release NAME, for x86-64 Linux.

toolchains.json has the releases, each with its commit and the SHA-256 of what is taken from it. To add one, copy both from
the release. It prints the fields `toolchain` and `compiler` of the settings. It needs `xz`, or for a release of the first
kind below `git` and x86-64 Linux.

- The first releases have only the compiler and the recorded results of the library's and the logic's proofs. The sources
  come from the commit, which Git checks, and this compiler makes the library's interfaces from them.
  `made` has the SHA-256 of those that Bazel makes at that commit.
- Later ones have an archive for each system and one with its proofs. That has everything.

It keeps only what a proof reads, and leaves out the library's own theorems, its compiled code and other systems' files.
"""
import gzip
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

from toolchain import Toolchain

REPOSITORY = "https://github.com/disturbing/rattle"
# Each of the library's crates with those that it names. Their order counts, as the interfaces depend on it: it is that of the
# BUILD files.
CRATES = {
    "core": [],
    "os": ["core"],
    "global": ["core"],
    "access": ["core", "os"],
    "alloc": ["core", "global"],
    "heap": ["core", "access", "os"],
    "std": ["core", "access", "alloc", "global", "heap", "os"],
}
READ = ["core", "access", "alloc", "os", "std"]
ENDS = ("contracts", "contracts.below", "contracts.layouts", "contracts.records")


def fetch(name, it, downloads):
    for file, expected in it["files"].items():
        at = downloads / file
        if not at.exists():
            print(f"downloading {file}", flush=True)
            with urllib.request.urlopen(f"{REPOSITORY}/releases/download/toolchain-{name}/{file}", timeout=120) as source, at.open("wb") as target:
                shutil.copyfileobj(source, target, 1 << 20)
        with at.open("rb") as data:
            found = hashlib.file_digest(data, "sha256").hexdigest()
        if found != expected:
            raise SystemExit(f"{file} has the SHA-256 {found}, and toolchains.json has {expected}")


def whole_release(files, work, folder):
    for file in files:
        with subprocess.Popen(["xz", "-dc", str(file)], stdout=subprocess.PIPE) as plain:
            with tarfile.open(fileobj=plain.stdout, mode="r|") as archive:
                archive.extractall(work, (it for it in archive if not it.name.endswith(".theorem")), filter="data")
        if plain.returncode:
            raise SystemExit(f"{file} is damaged")
    (release,) = work.glob("rattle-*-x86_64-linux")
    moves = {"bin/rattle": "rattle", "logic.hashes": "hashes", "checked": "checked", "logic": "logic"}
    moves |= {f"proofs/{crate}.{end}": f"std/{crate}.{end}" for crate in CRATES for end in ENDS}
    moves |= {f"lib/x86_64-linux/{crate}.{end}": f"std/{crate}.{end}" for crate in READ for end in ("rti", "rtc")}
    moves |= {name: name for name in ("LICENSE", "NOTICE", "notices", "BUILD-INFO")}
    for source, name in moves.items():
        shutil.move(release / source, folder / name)


def sources(commit, work):
    git = lambda *words: subprocess.run(["git", "-C", str(work), *words], check=True)
    git("init", "-q")
    git("sparse-checkout", "set", "antt/lib", "antt/port", "antt/third_party", "rattle/bazel", "rattle/library", "rattle/logic", "rattle/third_party", "x86-model")
    git("fetch", "-q", "--depth=1", "--no-tags", "--filter=blob:none", f"{REPOSITORY}.git", commit)
    git("remote", "add", "origin", f"{REPOSITORY}.git")
    git("config", "remote.origin.promisor", "true")
    git("checkout", "-q", "--detach", commit)


def make_call_table(top):
    """What rattle/logic/linux/table/call_table.bzl makes of the model of x86."""
    source = top / "rattle/logic/linux/table"
    children = {}
    for line in (source / "model.lock").read_text().splitlines():
        expected, path = line.split("  ")
        text = (top / "x86-model" / path).read_text()
        if text.startswith("-- Copyright "):
            text = re.sub(r"\A(?:--.*\n)*?-- (?:SPDX-License-Identifier: |Modified by ).*\n", "", text)
        if hashlib.sha256(text.encode()).hexdigest() != expected:
            raise SystemExit(f"{path} differs from the table's lock")
        target = source / "src" / path.split("/", 3)[3]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(re.sub(r"(?<![^\W_])(?<!_)(?:X86User|X86)\.(?=[A-Z])", "RattleCallTable.", text))
        at = target.with_suffix("")
        while at != source / "src":
            children.setdefault(at.parent, {})[f"pub mod {at.name}\n"] = None
            at = at.parent
    for folder, lines in children.items():
        if not folder.with_suffix(".antt").exists():
            (folder / "Lib.antt").write_text("".join(lines))


def list_logic(top, compiler, folder):
    """Copies the logic's libraries and writes their list, whose hashes the compiler has in it, too."""
    build = (top / "rattle/bazel/BUILD.bazel").read_text()
    own = {"std": "lib", "native": "lib/native", "text": "lib/native-text", "reals": "lib/reals", "collections": "port/collections", "seplogic": "port/seplogic"}
    known, lines = compiler.read_bytes(), []
    for part in ("compiler_logic", "stated_logic", "logic"):
        rule = re.search(rf'^logic\(\n    name = "{part}",.*?^\)', build, re.M | re.S)[0]
        for label, name in re.findall(r'^        "//(\S+)": "(\w+)",$', rule, re.M):
            source = (top / "antt" / own[label.removeprefix("antt:")] if label.startswith("antt:") else top / "rattle" / label) / "src"
            paths = sorted(str(it.relative_to(source)) for it in source.rglob("*.antt"))
            data = b"".join((source / it).read_bytes() + b"\0" for it in paths)
            line = f"{name} {hashlib.sha256(len(data).to_bytes(8, 'little') + data).hexdigest()} {' '.join(paths)}"
            # The last part is only for proofs, and the compiler has nothing of it.
            if part != "logic" and line.encode() not in known:
                raise SystemExit(f"the compiler was built with another {name}")
            lines.append(line)
            for it in paths:
                (folder / "logic" / name / it).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source / it, folder / "logic" / name / it)
    (folder / "hashes").write_text("\n".join(lines) + "\n")


def first_release(files, commit, sums, work, folder):
    compiler = folder / "rattle"
    with gzip.open(files[0]) as source, compiler.open("wb") as target:
        shutil.copyfileobj(source, target)
    compiler.chmod(0o755)
    top = work / "sources"
    top.mkdir()
    sources(commit, top)
    make_call_table(top)
    list_logic(top, compiler, folder)
    # The archive has one more of each step's results, under a name that says little.
    with tarfile.open(files[1]) as archive:
        archive.extractall(work, filter="data")
    wanted = {f"library/{crate}/{crate}.{end}": f"std/{crate}.{end}" for crate in CRATES for end in ENDS}
    for file in sorted((work / "checked").iterdir()):
        with tarfile.open(file) as archive:
            for it in archive:
                name = it.name.removeprefix("./")
                target = wanted.pop(name, None) or (f"checked/{name.removeprefix('bazel/checked_logic/')}" if name.startswith("bazel/checked_logic/") else None)
                if target and it.isfile():
                    (folder / target).parent.mkdir(parents=True, exist_ok=True)
                    with archive.extractfile(it) as source, (folder / target).open("wb") as to:
                        shutil.copyfileobj(source, to)
        file.unlink()
    if wanted or not (folder / "checked").is_dir():
        raise SystemExit(f"the recorded results lack {', '.join(wanted) or 'the logic'}")
    made = work / "made"
    made.mkdir()
    for crate, below in CRATES.items():
        words = ["interface", "--crate-name", crate, "--library-crates", crate, "--threads", "2", "--output", made / f"{crate}.rti"]
        words += [w for it in below for w in ("--interface", made / f"{it}.rti")] + [w for it in below for w in ("--codegen-interface", made / f"{it}.rtc")]
        subprocess.run([compiler, *words, "--codegen-output", made / f"{crate}.rtc", f"library/{crate}/src/lib.rt"], cwd=top / "rattle", check=True)
    for crate in READ:
        for end in ("rti", "rtc"):
            name = f"{crate}.{end}"
            found = hashlib.sha256((made / name).read_bytes()).hexdigest()
            print(found, name, flush=True)
            if found != sums[name]:
                raise SystemExit(f"{name} differs from that of the commit's own build, which is {sums[name]}")
            shutil.move(made / name, folder / f"std/{name}")
    with tarfile.open(files[2]) as archive:
        archive.extractall(folder / "notices", filter="data")


def main():
    name, folder = sys.argv[1], Path(sys.argv[2]).resolve()
    known = json.loads((Path(__file__).resolve().parent / "toolchains.json").read_text())
    if name not in known:
        raise SystemExit(f"toolchains.json has no {name}, only {', '.join(known)}")
    it = known[name]
    (folder / "std").mkdir(parents=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as work:
        downloads = Path(sys.argv[3] if len(sys.argv) > 3 else work).resolve()
        fetch(name, it, downloads)
        files, own = [downloads / file for file in it["files"]], Path(work) / "unpacked"
        own.mkdir()
        if files[0].name.endswith(".tar.xz"):
            whole_release(files, own, folder)
        else:
            first_release(files, it["commit"], it["made"], own, folder)
    names = [line.split(" ", 1)[0] for line in (folder / "hashes").read_text().splitlines()]
    about = {"commit": it["commit"], "rattle": "rattle", "hashes": "hashes", "checked": "checked", "logic": [[name, f"logic/{name}"] for name in names]}
    about |= {"std": "std", "all": ["core", "os", "access", "global", "alloc", "heap", "std"], "read": READ}
    (folder / "toolchain.json").write_text(json.dumps(about, indent=1))
    tools = Toolchain(folder / "toolchain.json")
    digest = tools.digest()
    (folder / "DIGEST").write_text(digest + "\n")
    print(json.dumps({"toolchain": digest, "compiler": tools.compiler()}))


if __name__ == "__main__":
    main()
