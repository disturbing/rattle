<!-- Copyright 2026 Open Rattle contributors -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# `rattle.exe` against the Linux compiler

Nothing here is proved. The test runs on a Windows machine and compares `rattle.exe` with what the Linux compiler wrote.

1. On Linux, after `bootstrap.sh`: `bootstrap/image/windows/write-shims.sh` and `build.ps1` (on Windows) make the DLL, then `bootstrap/windows.sh DLL` writes `build/windows/` (`rattle.exe`, `rattle_host.dll`, `std\`, `SHA256SUMS`), and `tests/windows/compiler/reference.sh OUT` writes the reference.
2. Copy `build/windows`, the reference and this folder to the Windows machine, and run `run.cmd -Build DIR -Reference DIR` (Windows PowerShell 5.1).

It prints one line for each of six steps: `--help`; the 21 library files equal by sha256 to the Linux compiler's; the eight first programs compiled, linked, run and compared with `expected.txt`; the three-crate proving chain; its verdict file equal by sha256; a false claim refused. The exit code is the number of the first step that failed. `-Plant byte|expected|claim` breaks one input on purpose, and the step it belongs to (2, 3, 6) must then fail.

`.github/workflows/windows-e2e.yml`, started by hand, does all of this, `../build/` and `threads.rt` on GitHub's Windows machines, from a compiler that our Linux runner builds first.

## `rattle.exe` builds itself

`../self/sources.sh OUT`, on Linux after `bootstrap/windows.sh --objects`, writes the sources of the compiler (three of its crates are generated, which needs AnTT and a Linux shell), the order of its crates, and the sha256 of the objects that Linux made of them. `../self/self_build.sh SOURCES BUILD WORK`, on Windows in Git's bash, then builds `rattle.exe` twice: the one that Linux built compiles and links stage 1, and stage 1 compiles and links stage 2. It needs no other compiler there. It fails unless both stages are the same bytes, in every object and in `rattle.exe`, and unless these are also the bytes that Linux made. Both are dev builds, with no proof, and the DLL beside them is the one that `build.ps1` made: `rattle.exe` doesn't build its Rust half.

Job `self-build` of the workflow runs it.
