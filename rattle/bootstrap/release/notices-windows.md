# Notices for Rattle on Windows

`bin/rattle.exe` is under the Apache License 2.0. It holds the compiler and what that adapts, and links nothing of the crates below. `bin/rattle_host.dll` holds AnTT, the crates below, Rust's standard library, and the parts of Microsoft's C runtime that the linker of Visual Studio puts into a program (`+crt-static`). Those come under the terms of Visual Studio, which let a program that is made with it be passed on with them. `bootstrap/release/package.py` copies each file unchanged, and fills in the last table.

| Part | Files |
|---|---|
| The compiler and the library, and the work that they adapt | `rattle/` |
| AnTT, and the work that it adapts. These also cover AnTT's libraries, which aren't linked. | `antt/` |
| The model of x86-64, whose tables the compiler's logic has | `x86-model/` |
| The standard library of TOOLCHAIN | `toolchain/` |

## Crates

Each has a folder in `crates/`.

| Crate | Version | License |
|---|---|---|
