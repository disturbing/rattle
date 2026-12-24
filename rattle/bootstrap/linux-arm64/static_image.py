#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
"""Joins an `aarch64-linux` Rattle program, what it imports and musl into one static executable.

`rattle arm64-link --target aarch64-linux --image X` writes a program for a dynamic linker. That needs the same
libc on the machine that runs it. This checks such a program, and links it with `static/main.rs`, which does the
dynamic linker's work. The result needs only the Linux kernel, so it runs on any distribution.

It needs Rust with its `aarch64-unknown-linux-musl` library, and no C compiler, linker or libc of the system's.
"""

from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RATTLE_DIR = HERE.parents[1]
REPO_DIR = RATTLE_DIR.parent
TARGET = "aarch64-unknown-linux-musl"

# The largest page that Linux has on this processor, and what the program's segments are aligned to.
PAGE = 0x10000
R_AARCH64_GLOB_DAT = 1025
R_AARCH64_RELATIVE = 1027
PT_LOAD, PT_DYNAMIC = 1, 2
DT_STRTAB, DT_SYMTAB, DT_RELA, DT_RELASZ, DT_STRSZ = 5, 6, 7, 8, 10
# The program calls this first, and `main.rs` has its own.
START = "__libc_start_main"


class Refused(RuntimeError):
    """The file isn't a program that this can join."""


def need(holds: bool, what: str) -> None:
    if not holds:
        raise Refused(f"error: {what}")


def pages(start: int, end: int) -> tuple[int, int]:
    """The whole pages from `start` to `end`, as an offset and a length."""
    return start, (end - start + PAGE - 1) // PAGE * PAGE


class Program:
    """A program as `emit_dynamic_executable` in compiler/backend/arm64/src/linux_elf.rt writes it."""

    def __init__(self, file: bytes) -> None:
        need(file[:7] == b"\x7fELF\x02\x01\x01" and len(file) >= 64, "the program is not a 64-bit ELF file")
        kind, machine = struct.unpack_from("<HH", file, 16)
        need((kind, machine) == (3, 183), "the program is not position-independent code for ARM64")
        self.entry, segments = struct.unpack_from("<QQ", file, 24)
        size, count = struct.unpack_from("<HH", file, 54)
        need(size == 56 and segments + size * count <= len(file), "the program's segments are malformed")

        loads, dynamic = [], None
        for index in range(count):
            fields = struct.unpack_from("<IIQQQQQQ", file, segments + size * index)
            kind, flags, offset, address, _, on_disk, in_memory, _ = fields
            if kind == PT_LOAD:
                need(offset == address and offset % PAGE == 0, "a segment's place in the file is not its address")
                need(offset + on_disk <= len(file) and on_disk <= in_memory, "a segment is cut off")
                loads.append((flags, address, on_disk, in_memory))
            elif kind == PT_DYNAMIC:
                dynamic = file[offset : offset + on_disk]
        need([it[0] for it in loads] == [4, 5, 6], "the program needs one segment to read, one to run and one to write")
        need(dynamic is not None, "the program has no imports. It is static already")
        constants, code, data = loads
        need(constants[1] == 0, "the program doesn't start at address 0")
        need(constants[2] == constants[3] and code[2] == code[3], "only the last segment can have more memory than bytes")
        need(constants[3] <= code[1] and code[1] + code[3] <= data[1], "the program's segments overlap")
        need(code[1] <= self.entry < code[1] + code[3], "the program starts outside its code")

        self.code = pages(code[1], code[1] + code[3])
        self.writable = pages(data[1], data[1] + data[3])
        self.end = sum(self.writable)
        # Whatever is between two segments was never meant to be in memory, and is only padding.
        self.bytes = file[: data[1] + data[2]]
        self.read_relocations(dict(struct.iter_unpack("<QQ", dynamic)), data)

    def read_relocations(self, tags: dict[int, int], data: tuple[int, int, int, int]) -> None:
        for tag in (DT_STRTAB, DT_SYMTAB, DT_RELA, DT_RELASZ, DT_STRSZ):
            need(tag in tags, f"the dynamic segment lacks tag {tag}")
        self.relocation_table = tags[DT_RELA]
        need(self.relocation_table % 8 == 0 and tags[DT_RELASZ] % 24 == 0, "the relocations are malformed")
        need(self.relocation_table + tags[DT_RELASZ] <= len(self.bytes), "the relocations are cut off")
        table = self.bytes[self.relocation_table :][: tags[DT_RELASZ]]
        strings = self.bytes[tags[DT_STRTAB] :][: tags[DT_STRSZ]]

        self.relocations, self.imports, self.import_table = 0, [], 0
        for place, info, addend in struct.iter_unpack("<QQQ", table):
            need(place % 8 == 0 and data[1] <= place <= data[1] + data[3] - 8, "a relocation is outside the data")
            if info == R_AARCH64_RELATIVE:
                need(not self.imports, "the relocations are out of order")
                need(addend <= self.end, "an address is outside the program")
                self.relocations += 1
                continue
            index = len(self.imports)
            self.import_table = self.import_table or place
            need(info == (index + 1) << 32 | R_AARCH64_GLOB_DAT, "a relocation is of an unknown kind")
            need(place == self.import_table + 8 * index, "the imports are out of order")
            (name,) = struct.unpack_from("<I", self.bytes, tags[DT_SYMTAB] + 24 * (index + 1))
            name = strings[name : strings.index(0, name)].decode("ascii")
            need(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) is not None, f"the import {name!r} has an unusual name")
            self.imports.append(name)
        need(self.imports[:1] == [START], f"the program doesn't import `{START}` first. Link it for glibc or musl")

    def rust(self, file: Path) -> str:
        """The module `payload` of `static/main.rs`. An import that nothing defines fails the link."""
        # The assembler names the imports, since Rust knows some of libc's functions and wants their types.
        listed = "".join(f'    ".quad {name}",\n' for name in ["rattle_start_main", *self.imports[1:]])
        path = str(file)
        need(re.search(r'["\\{}\n]', path) is None, f"the path {path!r} has a character that an assembler reads")
        return f"""// Generated by static_image.py.

unsafe extern "C" {{
    pub static rattle_payload: u8;
    pub static rattle_imports: [super::Function; IMPORTS];
}}

std::arch::global_asm!(
    ".pushsection .rattle, \\"a\\", @progbits",
    ".balign {PAGE}",
    ".hidden rattle_payload",
    ".globl rattle_payload",
    "rattle_payload:",
    ".incbin \\"{path}\\"",
    ".zero {self.end - len(self.bytes)}",
    ".popsection",
    ".pushsection .data.rel.ro.rattle_imports, \\"aw\\", @progbits",
    ".balign 8",
    ".hidden rattle_imports",
    ".globl rattle_imports",
    "rattle_imports:",
{listed}    ".popsection",
);

pub const ENTRY: usize = {self.entry};
pub const CODE: (usize, usize) = {self.code};
pub const WRITABLE: (usize, usize) = {self.writable};
pub const RELOCATION_TABLE: usize = {self.relocation_table};
pub const RELOCATIONS: usize = {self.relocations};
pub const IMPORT_TABLE: usize = {self.import_table};
pub const IMPORTS: usize = {len(self.imports)};
"""


def lay_out(program: Path, folder: Path) -> Program:
    """Writes `payload.bin` and `payload.rs` beside a copy of `main.rs`."""
    parsed = Program(program.read_bytes())
    folder.mkdir(parents=True, exist_ok=True)
    payload = folder / "payload.bin"
    payload.write_bytes(parsed.bytes)
    (folder / "payload.rs").write_text(parsed.rust(payload.resolve()), encoding="utf-8")
    shutil.copyfile(HERE / "static/main.rs", folder / "main.rs")
    return parsed


LINK_FLAGS = ["-Clinker=rust-lld", "-Clink-arg=--build-id=sha1", "-Clink-arg=-zmax-page-size=65536"]


def linker_environment() -> dict[str, str]:
    """On macOS, a nightly's `rust-lld` looks for LLVM in a folder that rustup doesn't fill."""
    environment = dict(os.environ)
    if sys.platform == "darwin":
        # antt's folder chooses the toolchain, as for Cargo.
        rustc = [os.environ.get("RUSTC", "rustc"), "--print", "sysroot"]
        sysroot = subprocess.run(rustc, cwd=REPO_DIR / "antt", capture_output=True, text=True, check=True).stdout.strip()
        environment["DYLD_FALLBACK_LIBRARY_PATH"] = f"{sysroot}/lib"
    return environment


def join(program: Path, output: Path, folder: Path, libraries: list[str]) -> None:
    """Links a program with some of rustc's `-l` and `-L` options. The compiler itself needs `join_compiler`."""
    lay_out(program, folder)
    subprocess.run(
        [os.environ.get("RUSTC", "rustc"), "--edition=2024", "--crate-name=image", "--target", TARGET, "-Copt-level=3"]
        + ["-Cpanic=abort", "--check-cfg=cfg(with_shims)", *LINK_FLAGS, *libraries, "-o", str(output.resolve())]
        + [str(folder.resolve() / "main.rs")],
        cwd=REPO_DIR / "antt",
        env=linker_environment(),
        check=True,
    )


def join_compiler(program: Path, shims: Path, output: Path, folder: Path, jobs: int, offline: bool) -> None:
    """Links the compiler with AnTT, from the shims that `rattle shims` wrote."""
    folder = folder.resolve()
    lay_out(program, folder / "image")
    shutil.copyfile(shims, folder / "image/antt.shims")
    # Cargo hashes a crate's path into its symbols, and that is relative only inside the workspace.
    for name, to in (("antt", REPO_DIR / "antt"), ("facade", RATTLE_DIR / "compiler/antt-facade"),
                     ("bootstrap", RATTLE_DIR / "bootstrap")):
        link = folder / name
        link.unlink(missing_ok=True)
        link.symlink_to(to)
    shutil.copyfile(HERE / "static/Cargo.toml", folder / "Cargo.toml")
    shutil.copyfile(REPO_DIR / "antt/Cargo.lock", folder / "Cargo.lock")

    # This toolchain's library and linker do for musl what a C compiler would do for another libc. The flags
    # are only for that target: a build script is for the machine that builds.
    environment = linker_environment()
    for name in ("RUSTFLAGS", "CARGO_ENCODED_RUSTFLAGS"):
        environment.pop(name, None)
    environment["CARGO_TARGET_AARCH64_UNKNOWN_LINUX_MUSL_RUSTFLAGS"] = " ".join([*LINK_FLAGS, "--cfg=with_shims"])
    subprocess.run(
        [os.environ.get("CARGO", "cargo"), "build", "--release", "--target", TARGET, "--jobs", str(jobs)]
        + ["--manifest-path", str(folder / "Cargo.toml"), "--target-dir", str(folder / "target")]
        + (["--offline"] if offline else []),
        cwd=REPO_DIR / "antt",  # which chooses the toolchain
        env=environment,
        check=True,
    )
    require_same_crates(folder / "Cargo.lock")
    output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(folder / "target" / TARGET / "release/image", output)


def require_same_crates(lock: Path) -> None:
    """Fails if Cargo has put into this lock file a crate from outside that AnTT's lacks, as ../steps.sh does."""
    def outside(path: Path) -> set[str]:
        return {line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith(("source ", "checksum "))}

    extra = outside(lock) - outside(REPO_DIR / "antt/Cargo.lock")
    need(not extra, f"{lock} has crates that antt's lock file lacks: {sorted(extra)}")
