# Verified WebAssembly: proofs written for VerifiedWasm (proposal)

Rattle code, contracts and AnTT proofs written for [VerifiedWasm](https://github.com/MuncleUscles/verified-wasm). Two submissions were accepted and merged into its `research` branch, covering 20 slots:

- [pull request 103](https://github.com/MuncleUscles/verified-wasm/pull/103): six x86 instruction encoders;
- [pull request 158](https://github.com/MuncleUscles/verified-wasm/pull/158): section and name decoding, memory setup and bulk copy, and f32/f64 operations.

**This directory does not build here.** It is not wired into Bazel and was not checked with this fork's compiler. It was built and checked with the Rattle SDK that VerifiedWasm pins.

## What is here

| Family | Modules | Upstream |
|---|---|---|
| Type, table and export sections | `type_section`, `table_section`, `exports`, `sections` | accepted (158) |
| UTF-8 export names | `names` | accepted (158) |
| Initial memory, `memory.copy`, `memory.fill` | `mem_init`, `mem_bulk`, `mem_pages` | accepted (158) |
| f32 and f64 arithmetic, rounding and comparisons | `float_det`, `float_ops`, `float_validate` | accepted (158) |
| x86 instruction encoders | `x86_ops`, `X86Enc*` | accepted (103) |
| 8, 16 and 64-bit loads and stores | `mem_narrow`, `mem_wide` | not submitted: another contributor's proof was merged first |

`jit_float.rt` is tested, not proved. So are opcode dispatch and the runtime's stack and memory handling around the proved functions.

These are the new modules only. The wiring into files VerifiedWasm already had, and the frozen specification and shared lemmas the proofs import, are in the merged artifacts: `research/artifacts/wasm-x86-encoder-family.json` and `research/artifacts/wasm-sections-mem-float-bundle.json` on the `research` branch.

The float proofs also need eleven `X86Float*.antt` modules. They are copies, with module names changed, of this repository's `rattle/compiler/backend/refinement/model/floats` and `model/arithmetic/src/Proofs/Logarithm.antt`, so they are not repeated here.

## Provenance

- Base: `MuncleUscles/verified-wasm`, branch `research` (Apache-2.0, see `LICENSE`), by the VerifiedWasm contributors.
- Changes on that base: the files here, written by AI coding agents (Claude) under the direction of this repository's owner.
