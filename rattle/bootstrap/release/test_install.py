#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests install.sh with small stand-ins for the archives, in a temporary folder and without a network.

A stand-in for `uname` first in the PATH gives each system's name, so every system's path is run on any of them.
Stand-ins for docker, git, gcc and xcrun fail the test if the installer runs them.
"""
from pathlib import Path
import os
import platform
import subprocess
import sys
import tempfile

import package

VERSION = "012345678"
SUPPORTED = {"arm64-macos": ("Darwin", "arm64"), "x86_64-linux": ("Linux", "x86_64")}
FEATURES = ["avx2", "bmi1", "bmi2", "fma", "abm", "popcnt", "sse4_2"]
UNSUPPORTED = {
    "x86_64-macos": ("Darwin", "x86_64"),
    "arm64-linux": ("Linux", "aarch64"),
    "x86_64-windows": ("MINGW64_NT-10.0", "x86_64"),
    "FreeBSD-amd64": ("FreeBSD", "amd64"),
}


def program(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{text}\n")
    path.chmod(0o755)


class World:
    def __init__(self, temp, systems):
        self.temp, self.dist, self.tools = temp, temp / "dist", temp / "tools"
        self.dist.mkdir()
        for system in systems:
            root = temp / "made" / f"rattle-{VERSION}-{system}"
            program(root / "bin/rattle", f'echo "{system} $*"')
            for target in package.TARGETS:
                (root / "lib" / target).mkdir(parents=True)
                (root / "lib" / target / "core.rti").touch()
            (root / "logic.hashes").write_text("std 01 Lib.antt\nnative 02 Lib.antt\n")
            package.write_archive(root, self.dist / f"{root.name}.tar.xz")
        root = temp / "proofs" / f"rattle-{VERSION}-arm64-macos"
        for name in ("proofs/core.theorem", "checked/logic"):
            (root / name).parent.mkdir(parents=True)
            (root / name).write_text(name)
        package.write_archive(root, self.dist / f"{root.name}-proofs.tar.xz")
        package.finish(self.dist)
        for name in ("docker", "podman", "git", "gcc", "cc", "xcrun", "xcodebuild"):
            program(self.tools / name, f'echo "{name}" >> {temp}/forbidden')
        program(self.tools / "sw_vers", 'echo "${MACOS_VERSION:-15.0}"')
        self.tries = 0

        # The installer reads no other file for the processor, so its tests can name one in place of it.
        self.cpuinfo, self.installer = temp / "cpuinfo", temp / "install.sh"
        script = (self.dist / "install.sh").read_text()
        assert script.count("/proc/cpuinfo") == 1
        self.installer.write_text(script.replace("/proc/cpuinfo", str(self.cpuinfo)))

    def install(self, system, home=None, macos="15.0", translated=False, features=FEATURES, proofs=0):
        flags = " ".join(["fpu", "sse4_1", "avx", *features, "avx512f"])
        self.cpuinfo.write_text(f"processor\t: 0\nflags\t\t: {flags}\nbugs\t\t: x\n\n" * 2)
        self.tries += 1
        home = home or self.temp / f"home{self.tries}"
        program(self.tools / "uname", f'case $1 in -s) echo "{system[0]}" ;; -m) echo "{system[1]}" ;; esac')
        program(self.tools / "sysctl", f'[ "$2" = sysctl.proc_translated ] && echo {int(translated)}')
        environment = {"PATH": f"{self.tools}:/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(self.temp / "nobody"),
                       "RATTLE_HOME": str(home / "rattle"), "RATTLE_BIN": str(home / "bin"),
                       "RATTLE_DOWNLOADS": self.dist.as_uri(), "MACOS_VERSION": macos, "RATTLE_PROOFS": str(proofs)}
        done = subprocess.run(["/bin/sh", self.installer], env=environment, capture_output=True, text=True)
        return done, home


def expect(condition, what, done):
    if not condition:
        sys.exit(f"FAILED: {what}\nexit {done.returncode}\n{done.stdout}{done.stderr}")
    print(f"ok: {what}")


def has_installed(home):
    return (home / "bin/rattle").exists() or any((home / "rattle").glob("*"))


def main():
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp).resolve()
        (temp / "all").mkdir()
        (temp / "usual").mkdir()
        world = World(temp / "usual", SUPPORTED)
        everything = World(temp / "all", [*SUPPORTED, "x86_64-linux-baseline", "arm64-linux"])
        for name, system in SUPPORTED.items():
            done, home = world.install(system)
            command = home / "bin/rattle"
            expect(done.returncode == 0 and command.exists(), f"installs on {name}", done)
            ran = subprocess.run([command, "a b", "c"], capture_output=True, text=True)
            expect(ran.stdout == f"{name} a b c\n", f"the command runs the compiler on {name}", ran)
            folder = home / f"rattle/rattle-{VERSION}-{name}"
            for target in package.TARGETS:
                crates = (folder / "lib" / target / "std.crates").read_text()
                expect(crates.count(f"={folder}/lib/{target}/") == 7, f"names the library for {target} on {name}", done)
            expect(f"--target {name} " in done.stdout and f"/lib/{name}/std.crates" in done.stdout,
                   f"says how to build for {name}", done)
            expect((folder / "logic.words").read_text() == f"--logic-hashes {folder}/logic.hashes --logic std={folder}/logic/std "
                   f"--logic native={folder}/logic/native\n", f"names the logic on {name}", done)
            again, _ = world.install(system, home)
            expect(again.returncode == 0 and "already" in again.stdout, f"runs again on {name}", again)
            expect(sorted(it.name for it in (home / "rattle").iterdir()) == [f"rattle-{VERSION}-{name}"],
                   f"leaves nothing else on {name}", again)

        def has_proofs(home):
            folder = home / f"rattle/rattle-{VERSION}-arm64-macos"
            return all((folder / it).exists() for it in ("proofs/core.theorem", "checked/logic", "bin/rattle"))

        done, home = world.install(SUPPORTED["arm64-macos"], proofs=1)
        expect(done.returncode == 0 and has_proofs(home), "installs the proofs if asked", done)
        done, home = world.install(SUPPORTED["arm64-macos"])
        expect(done.returncode == 0 and not has_proofs(home), "leaves the proofs out if not asked", done)
        done, _ = world.install(SUPPORTED["arm64-macos"], home, proofs=1)
        expect(done.returncode == 0 and has_proofs(home), "adds the proofs to an install", done)
        done, home = world.install(SUPPORTED["x86_64-linux"], proofs=1)
        expect(done.returncode == 1 and "no recorded proofs for x86_64-linux" in done.stderr and not has_installed(home),
               "says when a system has no proofs", done)

        done, home = world.install(("Darwin", "x86_64"), translated=True)
        expect(done.returncode == 0 and "arm64-macos" in done.stdout, "installs the native one under Rosetta", done)
        done, home = world.install(("Darwin", "arm64"), macos="14.7.1")
        expect(done.returncode == 1 and "macOS 15" in done.stderr and not has_installed(home), "refuses macOS 14", done)

        for missing in [[it] for it in FEATURES] + [["avx2", "bmi2", "fma"], FEATURES]:
            features = [it for it in FEATURES if it not in missing]
            names = ", ".join(missing)
            done, home = world.install(SUPPORTED["x86_64-linux"], features=features)
            expect(done.returncode == 1 and f"lacks: {' '.join(missing)}. " in done.stderr
                   and "isn't published yet" in done.stderr and "`-cpu host`" in done.stderr
                   and "Downloading" not in done.stdout and not home.exists(),
                   f"refuses a processor without {names} while it has no build", done)
            done, home = everything.install(SUPPORTED["x86_64-linux"], features=features)
            folders = [it.name for it in (home / "rattle").glob("*")]
            expect(done.returncode == 0 and folders == [f"rattle-{VERSION}-x86_64-linux-baseline"]
                   and f"lacks: {' '.join(missing)}. " in done.stdout and "--target x86_64-linux --crate-name" in done.stdout,
                   f"gives a processor without {names} the baseline build", done)
        done, home = everything.install(SUPPORTED["x86_64-linux"])
        folders = [it.name for it in (home / "rattle").glob("*")]
        expect(done.returncode == 0 and folders == [f"rattle-{VERSION}-x86_64-linux"] and "lacks" not in done.stdout,
               "gives a processor with every feature the usual build", done)

        done, home = everything.install(("Linux", "aarch64"))
        folder = home / f"rattle/rattle-{VERSION}-arm64-linux"
        expect(done.returncode == 0 and folder.exists() and "--target aarch64-linux " in done.stdout
               and f"{folder}/lib/aarch64-linux/std.crates" in done.stdout, "installs on arm64-linux once it has an archive", done)

        for name, system in UNSUPPORTED.items():
            done, home = world.install(system)
            expect(done.returncode == 1 and f"for {name}." in done.stderr and "docker" not in done.stderr.lower()
                   and not has_installed(home), f"refuses {name} clearly", done)

        done, home = world.install(SUPPORTED["arm64-macos"], world.temp / "with space")
        expect(done.returncode == 1 and not has_installed(home), "refuses a folder with a space", done)

        home = world.temp / "taken"
        program(home / "bin/rattle", "echo mine")
        before = (home / "bin/rattle").read_text()
        done, _ = world.install(SUPPORTED["arm64-macos"], home)
        expect(done.returncode == 1 and (home / "bin/rattle").read_text() == before and not (home / "rattle").exists(),
               "leaves another program's `rattle` alone", done)

        proofs = world.dist / f"rattle-{VERSION}-arm64-macos-proofs.tar.xz"
        proofs.write_bytes(proofs.read_bytes() + b"x")
        done, home = world.install(SUPPORTED["arm64-macos"], proofs=1)
        expect(done.returncode == 1 and "wrong checksum" in done.stderr and not has_installed(home),
               "installs nothing if only the proofs are damaged", done)
        for archive in world.dist.glob("*.tar.xz"):
            data = bytearray(archive.read_bytes())
            data[len(data) // 2] ^= 1
            archive.write_bytes(data)
        done, home = world.install(SUPPORTED["arm64-macos"])
        expect(done.returncode == 1 and "wrong checksum" in done.stderr and not has_installed(home),
               "installs nothing with a wrong checksum", done)
        for archive in world.dist.glob("*.tar.xz"):
            archive.unlink()
        done, home = world.install(SUPPORTED["arm64-macos"])
        expect(done.returncode == 1 and "couldn't download" in done.stderr and not has_installed(home),
               "installs nothing without a download", done)

        for each in (world, everything):
            expect(not (each.temp / "forbidden").exists(), "runs no docker, git, compiler or Xcode tool", done)
            expect(not (each.temp / "nobody").exists(), "leaves HOME alone", done)


if __name__ == "__main__":
    main()
