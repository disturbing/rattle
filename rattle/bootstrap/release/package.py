#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Packs a compiler as a release archive, and writes the installer and checksums of the archives.

    package.py notices build/notices            # for macOS; Linux has bootstrap/notices.sh
    package.py pack --system arm64-macos --compiler build/rattle --notices build/notices dist
    package.py pack-proofs --system arm64-macos --proofs build/library-proofs --checked build/logic-cache/checked_linux_logic dist
    package.py finish dist                      # when the archives of all systems are there

`pack` runs on the system that it packs for, since the compiler itself compiles the library. The same tree, compiler,
notices and version of Python give the same bytes. An archive holds:

    bin/        the compiler, and on macOS the prover's library beside it
    lib/TARGET/ each library crate, compiled for a target: .rti and .rtc to check against, .rtb to make code from.
                For x86-64 also its machine code, .rts (.rto for --baseline), and .rtg, the bodies that others copy
    library/    the library's sources and specs, to read
    logic/      the logic that proofs are checked with, by the names in logic.hashes
    notices/    all licenses and notices
    BUILD-INFO  the commit, and the checksums of the files in bin/

The archive of `pack-proofs` adds to that folder what macos/prove_library.py made with the same compiler:

    proofs/     the contracts and the theorem of each library crate that has a proof
    checked/    the logic as the compiler checked it
"""
from pathlib import Path
import argparse
import hashlib
import io
import json
import lzma
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
RATTLE = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "macos"))
import generate_sources  # noqa: E402
import prove_macos  # noqa: E402

REPO = RATTLE.parent
FACADE = REPO / "build/macos-facade-dylib"

# What `build` takes the compiled library for. x86_64-windows isn't here, since `build` writes no Windows program.
TARGETS = ("x86_64-linux", "arm64-macos", "aarch64-linux")

# In the order of their dependencies, with those.
CRATES = {
    "core": (),
    "os": ("core",),
    "access": ("core", "os"),
    "global": ("core",),
    "alloc": ("core", "global"),
    "heap": ("core", "os", "access", "alloc"),
    "std": ("core", "os", "access", "heap", "global", "alloc"),
}

# The systems that an archive can be for. install.sh chooses among them.
SYSTEMS = {
    "arm64-macos": ("rattle", "libantt_facade.dylib"),
    "arm64-linux": ("rattle",),
    "x86_64-linux": ("rattle",),
    "x86_64-linux-baseline": ("rattle",),  # for processors without AVX2 and what came with it
}

LICENSES = re.compile(r"^(MIT|Apache-2\.0|LLVM-exception|Unlicense|0BSD|Zlib|Unicode-3\.0|OR|AND|WITH|[ ()/])+$")
NOTICE = re.compile(r"^((UN)?LICEN[CS]E|NOTICE|COPY|AUTHORS)", re.IGNORECASE)


def run(*words, **options):
    return subprocess.run([str(word) for word in words], check=True, stdout=subprocess.PIPE, text=True, **options).stdout


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def commit(allow_dirty):
    if run("git", "status", "--porcelain", "--untracked-files=no", cwd=REPO) and not allow_dirty:
        sys.exit("Commit the changes first, or the archive would name a commit that it isn't made from.")
    return run("git", "rev-parse", "HEAD", cwd=REPO).strip()


# ---- Notices, as in bootstrap/notices.sh, which is for the static Linux executable


def copy_notices(source, target):
    """Copies each license and notice below `source`, with its path."""
    found = [Path(folder, name).relative_to(source) for folder, folders, names in os.walk(source)
             if not folders.__setitem__(slice(None), [it for it in folders if it not in ("build", "target")])
             for name in names if NOTICE.match(name)]
    for path in found:
        (target / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / path, target / path)
    return found


def crates_of(manifest):
    """The packages that a manifest's lock file has, by name and version. Cargo only unpacks them."""
    found = json.loads(run("cargo", "metadata", "--quiet", "--format-version", 1, "--filter-platform",
                           "aarch64-apple-darwin", "--manifest-path", manifest, cwd=REPO / "antt"))
    return {(it["name"], it["version"]): it for it in found["packages"]}


def crate_row(name, version, linked, target):
    """Copies a crate's notices, and gives its line of the table."""
    crate = linked.get((name, version))
    if not crate:
        with tempfile.TemporaryDirectory() as temp:
            manifest = Path(temp, "Cargo.toml")
            manifest.write_text('[package]\nname = "fetch"\nedition = "2024"\n[lib]\npath = "none.rs"\n[workspace]\n'
                                f'[dependencies]\n{name} = {{ version = "={version}", default-features = false }}\n')
            crate = crates_of(manifest)[name, version]
    if not LICENSES.match(crate["license"] or ""):
        sys.exit(f"Someone has to read the license of {name} {version}: {crate['license']}")
    if not copy_notices(Path(crate["manifest_path"]).parent, target / f"crates/{name}-{version}"):
        sys.exit(f"{name} {version} has no license file")
    return f"| {name} | {version} | {crate['license']} |\n"


def notices(output):
    """What the macOS compiler and the prover's library hold, whose crates build_rattle.py has built."""
    if output.exists():
        sys.exit(f"{output} is already there")
    with tempfile.TemporaryDirectory() as temp:
        collect_notices(Path(temp, "notices"))
        shutil.copytree(Path(temp, "notices"), output)


def collect_notices(target):
    antt = REPO / "antt"
    copy_notices(RATTLE, target / "rattle")
    copy_notices(antt, target / "antt")
    copy_notices(REPO / "x86-model", target / "x86-model")

    toolchain = Path(run("rustc", "--print", "sysroot", cwd=antt).strip())
    documents = toolchain / "share/doc/rust"
    (target / "toolchain/licenses").mkdir(parents=True)
    shutil.copyfile(documents / "COPYRIGHT-library.html", target / "toolchain/COPYRIGHT-library.html")
    for name in ("Apache-2.0", "BSD-2-Clause", "LLVM-exception", "MIT", "NCSA", "Unicode-3.0"):
        shutil.copyfile(documents / f"licenses/{name}.txt", target / f"toolchain/licenses/{name}.txt")

    tree = run("cargo", "tree", "--quiet", "--manifest-path", FACADE / "Cargo.toml", "--target", "aarch64-apple-darwin",
               "--edges", "normal,no-proc-macro", "--no-dedupe", "--prefix", "none", cwd=antt)
    crates = set(re.findall(r"^(\S+) v(\S+)$", tree, re.MULTILINE))
    # The standard library's own notice leaves some of its crates out. Its files hold their paths.
    for file in (toolchain / "lib/rustlib/aarch64-apple-darwin/lib").glob("*.r*"):
        for name, version in re.findall(rb"/rust/deps/([a-z0-9_-]+)-([0-9.]+)/", file.read_bytes()):
            crates.add((name.decode(), version.decode()))
    crates = {it for it in crates if it[0] not in ("getopts", "rustc-literal-escaper")}  # only tests and macros link them
    crates.add(("compiler_builtins", "0.1.160"))  # the toolchain's own copy has no license file

    linked = crates_of(FACADE / "Cargo.toml")
    rows = "".join(crate_row(name, version, linked, target) for name, version in sorted(crates))
    (target / "README.md").write_text((HERE / "notices-macos.md").read_text().replace(
        "TOOLCHAIN", run("rustc", "--version", cwd=antt).strip()) + rows)
    print(f"the notices have {len(crates)} crates")


# ---- Archives


def check_macos(files):
    """The files may load only what macOS has, and name no folder of this machine."""
    for file in files:
        for line in run("otool", "-L", file).splitlines()[1:]:
            path = line.split()[0]
            if not path.startswith(("/usr/lib/", "/System/")) and path != "@loader_path/libantt_facade.dylib":
                sys.exit(f"{file} needs {path}, which macOS doesn't have")
        run("codesign", "--verify", "--strict", file)


def compile_library(compiler, target, folder):
    """The paths are relative, since the compiler may keep them for its messages. A target has files of its own, since
    a source file can have a twin that takes its place for one target."""
    folder.mkdir(parents=True)
    for name, deps in CRATES.items():
        flags = ["--target", target, "--crate-name", name, "--library-crates", ",".join(CRATES)]
        for dep in deps:
            flags += ["--interface", folder / f"{dep}.rti", "--codegen-interface", folder / f"{dep}.rtc"]
        root = f"library/{name}/src/lib.rt"
        run(compiler, "interface", *flags, "--codegen-output", folder / f"{name}.rtc",
            "--output", folder / f"{name}.rti", root, cwd=RATTLE)
        if target.startswith(("arm64-", "aarch64-")):
            run(compiler, "bodies", *flags, "--output", folder / f"{name}.rtb", root, cwd=RATTLE)
            continue
        run(compiler, "bodies", *flags, "--output", folder / f"{name}.rtb",
            "--export-output", folder / f"{name}.rtg", root, cwd=RATTLE)
        run(compiler, "object", "--target", target, "--crate-name", name, "--output", folder / f"{name}.rts",
            folder / f"{name}.rtb", *(folder / f"{dep}.rtg" for dep in deps), cwd=RATTLE)
        run(compiler, "object", "--baseline", *flags, "--output", folder / f"{name}.rto", root, cwd=RATTLE)


def copy_sources(target):
    """What git has of the crates, with a file for each link to third_party."""
    names = run("git", "ls-files", "-z", "--", *(f"library/{name}" for name in CRATES), cwd=RATTLE).split("\0")
    for name in filter(None, names):
        source, copy = RATTLE / name, target / Path(name).relative_to("library")
        if name.split("/")[2] in ("tests", "proofs"):
            continue
        copy.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, copy)
        else:
            shutil.copyfile(source, copy)


def copy_logic(root):
    hashes = []
    for name, source in prove_macos.collect_logic_libraries():
        hashes.append(generate_sources.hash_library(name, source))
        for folder, _, files in os.walk(source, followlinks=True):
            for file in (Path(folder, it) for it in files if it.endswith(".antt")):
                copy = root / "logic" / name / file.relative_to(source)
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(file, copy)
    (root / "logic.hashes").write_text("".join(hashes))


def check_names_no_folder(root):
    names = [os.fsencode(Path.home()), os.fsencode(REPO)]
    for file in root.rglob("*"):
        if file.is_file():
            data = file.read_bytes()
            if any(name in data for name in names):
                sys.exit(f"{file.relative_to(root)} names a folder of this machine")


def pack_proofs(system, proofs, checked, output, allow_dirty):
    name = f"rattle-{commit(allow_dirty)[:9]}-{system}"
    crates = [it for it in CRATES if (proofs / f"{it}.theorem").exists() and (proofs / f"{it}.typing").exists()]
    if any(dep not in crates for it in crates for dep in CRATES[it]):
        sys.exit("a crate has a theorem, but one below it has none")
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp, name)
        (root / "proofs").mkdir(parents=True)
        for crate in crates:
            for suffix in ("contracts", "contracts.below", "contracts.layouts", "contracts.records", "theorem"):
                shutil.copyfile(proofs / f"{crate}.{suffix}", root / f"proofs/{crate}.{suffix}")
        shutil.copytree(checked, root / "checked")
        check_names_no_folder(root)
        output.mkdir(parents=True, exist_ok=True)
        archive = output / f"{name}-proofs.tar.xz"
        write_archive(root, archive)
    print(f"{archive}: {archive.stat().st_size:,} bytes, for {', '.join(crates)}")


def pack(system, compiler, given_notices, output, allow_dirty):
    head = commit(allow_dirty)
    name = f"rattle-{head[:9]}-{system}"
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp, name)
        (root / "bin").mkdir(parents=True)
        binaries = [root / "bin" / it for it in SYSTEMS[system]]
        for file in binaries:
            shutil.copyfile(compiler.parent / file.name, file)
            file.chmod(0o755)
        if system.endswith("-macos"):
            check_macos(binaries)
        for target in TARGETS:
            compile_library(binaries[0], target, root / "lib" / target)
        copy_sources(root / "library")
        copy_logic(root)
        shutil.copytree(given_notices, root / "notices")
        shutil.copyfile(REPO / "LICENSE", root / "LICENSE")
        shutil.copyfile(REPO / "NOTICE", root / "NOTICE")
        (root / "BUILD-INFO").write_text(f"commit {head}\nsystem {system}\ntargets {' '.join(TARGETS)}\n" + "".join(
            f"{sha256(file.read_bytes())}  bin/{file.name}\n" for file in binaries))
        check_names_no_folder(root)
        output.mkdir(parents=True, exist_ok=True)
        archive = output / f"{name}.tar.xz"
        write_archive(root, archive)
    print(f"{archive}: {archive.stat().st_size:,} bytes")


def write_archive(root, archive):
    """Its bytes depend only on the names, the contents and whether each file can run."""
    with lzma.open(archive, "wb", preset=9) as stream, tarfile.open(fileobj=stream, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for path in [root, *sorted(root.rglob("*"))]:
            member = tarfile.TarInfo(str(path.relative_to(root.parent)))
            if path.is_dir():
                member.type, member.mode = tarfile.DIRTYPE, 0o755
                tar.addfile(member)
            else:
                data = path.read_bytes()
                member.size, member.mode = len(data), 0o755 if path.parent.name == "bin" else 0o644
                tar.addfile(member, io.BytesIO(data))


def finish(output):
    """Every archive has to be of one commit, as the installer downloads them all from one release."""
    archives = sorted(output.glob("rattle-*.tar.xz"))
    found = [re.fullmatch(r"rattle-([0-9a-f]{9})-(.+)\.tar\.xz", it.name) for it in archives]
    versions = {it[1] for it in found if it}
    if not all(found) or len(versions) != 1 or any(it[2].removesuffix("-proofs") not in SYSTEMS for it in found):
        sys.exit(f"{output} has to hold archives of one commit, for systems of {', '.join(SYSTEMS)}")
    rows = "\n".join(f"    {it[2]}) echo {sha256(file.read_bytes())} ;;" for it, file in zip(found, archives))
    script = (HERE / "install.sh").read_text()
    for key, value in {"VERSION": versions.pop(), "CHECKSUMS": rows, "SYSTEMS": ", ".join(it[2] for it in found if not it[2].endswith("-proofs"))}.items():
        if script.count(f"@{key}@") != 1:
            sys.exit(f"install.sh has to have @{key}@ once")
        script = script.replace(f"@{key}@", value)
    installer = output / "install.sh"
    installer.write_text(script)
    installer.chmod(0o755)
    sums = "".join(f"{sha256(file.read_bytes())}  {file.name}\n" for file in [*archives, installer])
    (output / "SHA256SUMS").write_text(sums)
    print(sums, end="")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = parser.add_subparsers(dest="step", required=True)
    step = steps.add_parser("notices")
    step.add_argument("target", type=Path)
    step = steps.add_parser("pack")
    step.add_argument("--system", required=True, choices=SYSTEMS)
    step.add_argument("--compiler", required=True, type=Path)
    step.add_argument("--notices", required=True, type=Path)
    step.add_argument("--allow-dirty", action="store_true", help="for a trial, not for a release")
    step.add_argument("output", type=Path)
    step = steps.add_parser("pack-proofs")
    step.add_argument("--system", required=True, choices=SYSTEMS)
    step.add_argument("--proofs", required=True, type=Path)
    step.add_argument("--checked", required=True, type=Path)
    step.add_argument("--allow-dirty", action="store_true", help="for a trial, not for a release")
    step.add_argument("output", type=Path)
    step = steps.add_parser("finish")
    step.add_argument("output", type=Path)
    given = parser.parse_args()
    if given.step == "notices":
        notices(given.target.resolve())
    elif given.step == "pack":
        pack(given.system, given.compiler.resolve(), given.notices.resolve(), given.output.resolve(), given.allow_dirty)
    elif given.step == "pack-proofs":
        pack_proofs(given.system, given.proofs.resolve(), given.checked.resolve(), given.output.resolve(), given.allow_dirty)
    else:
        finish(given.output.resolve())


if __name__ == "__main__":
    main()
