# Verified WebAssembly: proofs written for VerifiedWasm (proposal)

Rattle code, contracts and AnTT proofs for 21 open slots of [VerifiedWasm](https://github.com/MuncleUscles/verified-wasm), submitted there as [pull request 103](https://github.com/MuncleUscles/verified-wasm/pull/103).

**This directory does not build here.** It is not wired into Bazel and was not checked with this fork's compiler. It was built and checked with the Rattle SDK that VerifiedWasm pins.

## What is here

| Family | Modules |
|---|---|
| Type, function and table sections | `sections`, `type_section`, `table_section` |
| UTF-8 export names | `names` |
| 8, 16 and 64-bit linear memory loads and stores | `mem_narrow`, `mem_wide` |
| f32 and f64 arithmetic, rounding and comparisons | `float_det`, `float_ops`, `ctz` |
| x86 instruction encoders | `x86_ops`, `specs/X86Enc.antt`, `proofs/X86Enc*.antt` |

`shared-files.patch` holds the edits to files that VerifiedWasm already had.

The float proofs also need eleven `X86Float*.antt` modules. They are copies, with module names changed, of this repository's `rattle/compiler/backend/refinement/model/floats` and `model/arithmetic/src/Proofs/Logarithm.antt`, so they are not repeated here.

`jit_float.rt` is tested, not proved. So are opcode dispatch and the runtime's stack and memory handling around the proved functions.

## Provenance

- Base: `MuncleUscles/verified-wasm`, branch `research`, commit `5652a9d761ee4a5a77d8fe3baca33e684c3c2a7b` (Apache-2.0, see `LICENSE`), by the VerifiedWasm contributors.
- Changes on that base: the files here, written by AI coding agents (Claude) under the direction of this repository's owner.
- The frozen specification and shared lemmas that the proofs import are not copied. Get them from the base commit.

To check the proofs, apply `shared-files.patch` to the base commit, copy `crates/` over it, take the `X86Float*.antt` modules from pull request 103's artifact, and follow VerifiedWasm's build instructions.
