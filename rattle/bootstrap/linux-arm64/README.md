# Native ARM64 Linux (`aarch64-linux`) Bootstrap & Self-Host

One-command driver for building and self-hosting the full 210-crate `rattle` compiler + embedded `libantt_facade.so` prover natively on ARM64 Linux (Raspberry Pi 4/5, AWS Graviton, Arch Linux ARM, Debian/Ubuntu, or `linux/arm64` Docker).

## Quickstart

### 1. Native 2-stage fixed-point self-host on ARM64 Linux (or in `linux/arm64` Docker)

```bash
python3 rattle/bootstrap/linux-arm64/build_rattle_linux.py self-host \
  --compiler build/linux-rattle/rattle \
  --so build/linux-rattle/libantt_facade.so \
  --out-dir build/linux-rattle-verified \
  -j 8
```

To rebuild `libantt_facade.so` from `antt/` + freshly generated `antt.shims` via Cargo, omit `--so` (add `--offline` if `~/.cargo/registry` is already populated):

```bash
python3 rattle/bootstrap/linux-arm64/build_rattle_linux.py self-host \
  --compiler build/linux-rattle/rattle \
  --offline \
  -j 8
```

### 2. One static file for any distribution (`--static`)

```bash
rustup target add aarch64-unknown-linux-musl   # for the toolchain in antt/rust-toolchain.toml
python3 rattle/bootstrap/linux-arm64/build_rattle_linux.py self-host \
  --compiler build/rattle --static -j 8
```

`rattle` then has AnTT and musl in it, so it needs no libc, no `libantt_facade.so` and no dynamic linker. The dynamic build needs all three, and a glibc at least as new as the one that Cargo linked the library with. Building it takes Rust and Python, and no C compiler. `bootstrap` also takes `--static`, and works from macOS with a `rattle` that runs there.

[`static_image.py`](static_image.py) does the join. `arm64-link` writes the program for a dynamic linker, as always. The script checks that file, and links it into a small Rust program for musl. At the start, [`static/main.rs`](static/main.rs) relocates it, fills in its imports and sets its pages' permissions, with none both writable and executable. The program isn't copied, so starting it costs little. An import that nothing defines fails the link.

```bash
# Joins a program that calls C, and runs it in an empty root on ARM64 Linux. Docker is only the test bench.
RATTLE=build/rattle python3 -B rattle/bootstrap/linux-arm64/tests/run_static_test.py
```

No theorem covers ARM64 code, the join or the foreign code, so every build here is `--unproved`. `rattle build` on this host makes ARM64 Linux programs unless it is given another `--target`. The steps for proofs are for `x86_64-linux` on every host, so give them, `verdict` and the `interface` steps before them the same `--target`.

### 3. Custom ELF dynamic linkers (`--dynamic-linker`)

By default, dynamic-PIE `aarch64-linux` binaries target glibc (`/lib/ld-linux-aarch64.so.1`, `DT_NEEDED` = `libc.so.6`, `libm.so.6`, `libpthread.so.0`, entry via `__libc_start_main`).

Pass `--dynamic-linker <path>` on `build`, `arm64-link`, or `verdict` to target other ARM64 Linux dynamic linkers:

| Target Environment | Flag | `DT_NEEDED` | Startup Entry |
|---|---|---|---|
| **glibc** (Debian, Ubuntu, Arch Linux ARM, Fedora) | *(default)* `/lib/ld-linux-aarch64.so.1` | `libc.so.6`, `libm.so.6`, `libpthread.so.0` | `__libc_start_main` |
| **Alpine / musl** | `--dynamic-linker /lib/ld-musl-aarch64.so.1` | `libc.musl-aarch64.so.1` | `__libc_start_main` |
| **Android Bionic** | `--dynamic-linker /system/bin/linker64` | `libc.so`, `libm.so` | `__libc_init` |

Run the end-to-end Alpine musl + Android Bionic ELF test suite:

```bash
./rattle/bootstrap/linux-arm64/tests/run_musl_and_bionic_test.sh
```
