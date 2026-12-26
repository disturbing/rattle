# d-rattle curation rules

This file is the contribution policy for [`disturbing/rattle`](https://github.com/disturbing/rattle), which releases as **d-rattle**. Human maintainers and AI reviewers use it to classify every pull request as Core Language or Extension, then accept, hold for trusted-base review, or reject.

The machine-oriented rubric (verdicts, path globs, precedence) is [`.github/AI_REVIEWER_RULES.md`](.github/AI_REVIEWER_RULES.md). Pull requests use [`.github/PULL_REQUEST_TEMPLATE.md`](.github/PULL_REQUEST_TEMPLATE.md).

d-rattle is a caretaker: it curates community work that [`anthropics/rattle`](https://github.com/anthropics/rattle) is not accepting, until Anthropic or another official maintainer adopts it. It is not a general Rattle ecosystem.

## Core Language vs Extension

Classify by **what the change is for**, then confirm with **which paths it touches**. Intent does not override a matching out-of-scope path. A Core bugfix that also lands a web stack is an Extension until the extra tree is removed.

### In-scope (Core Language)

Take these when they improve the compiler, proofs, or the compile/runtime loop, without growing the trusted base casually. **Linux x86-64 verified O3 remains the north star:** byte-identical on that target, incremental builds toward sub-100ms, a small TCB, Apache-2.0 only with provenance.

| Area | Examples |
|---|---|
| Compiler correctness | Miscompilation fixes, MIR lowering bugs, type-checker or borrow-checker faults that change generated code |
| Soundness and AnTT | Kernel, elaborator, or cache bugs that could admit a false theorem; proof-checker fixes |
| Compile-time / bootstrap / incremental | Faster `rattle build`, incremental rebuilds toward sub-100ms, shorter `bootstrap.sh` stages, Bazel/AnTT check time |
| Runtime / O3 | Backend, codegen, allocator, or stdlib changes that make verified O3 binaries faster without weakening contracts. Linux x86-64 verified output must stay byte-identical |
| Security hardening | Closing holes listed in [the threat model](rattle/docs/THREAT_MODEL.md), cache isolation, bootstrap integrity |
| Minimal core primitives / stdlib | Small `core` / `alloc` / `std` APIs needed by the compiler or by verified systems programs, with contracts |
| Reproducible build / release / CI | Pinning, verification of `bazel test` and bootstrap, Battleship CI, provenance of cherry-picks, multi-platform release artifacts with SHA-256 checksums |
| Multi-OS host and cross-target | Host and target: Windows x86-64, macOS on Apple silicon, macOS on Intel, ARM64 Linux. AnTT on each of these hosts, and cross compilation, that do not change Linux x86-64 verified bytes. Unverified targets stay explicitly `--unproved` |
| Baseline x86-64 target | Programs, and a compiler, for x86-64 processors without AVX2. It is a separate `--unproved` choice that no proof step takes, and it leaves the default x86-64-v3 output byte-identical. A proved baseline changes the theorem's processor model, so it is a trusted-base change |
| More processor types | A native code generator for another processor, ARM64 first (Apple silicon, then ARM64 Linux): instructions, registers, calling convention, the shared optimizer behind it, and a processor model for its proofs. Linux x86-64 verified output stays byte-identical. Code that no theorem covers stays explicitly `--unproved` |
| WASM compiler target | Evaluating Apache-2.0 compiler-target work such as [`davesnx/rattle-wasm`](https://github.com/davesnx/rattle-wasm), core wasm32 models, and verified translation checking. Browser/web-app products are still Extensions |

The verified target is x86-64 Linux with AVX2, as in [rattle/README.md](rattle/README.md). Work that makes that target faster, safer, or more correct is Core. Host and extra-target work is Core only on the tracks above, and only while Linux x86-64 verified output stays byte-identical. Web apps and other products around Rattle are not.

### Out-of-scope (Extensions)

Reject these, or ask the author to keep them in a separate repository. Pointing at [`openrattleorg/rattle`](https://github.com/openrattleorg/rattle) is appropriate when that tree already hosts the idea; this fork will not merge it here.

| Area | Examples (reject) |
|---|---|
| Web frameworks / web-app stacks | HTTP servers, browser UI, `stack/`-style application monorepos, WASM-as-web-app-product. A wasm32 **compiler target** is Core; a web app that compiles to WASM is not |
| UI / GPU / game frameworks | GPU runtimes, game engines, windowing, Metal/CUDA/Vulkan product layers |
| Package managers / registries | Crates.io-like registries, lockfile ecosystems, `cargo-rattle`, extra package managers besides Bazel as used today |
| Non-essential platform products | iOS, Android, or kitchen-sink ports outside the Windows / macOS / ARM64 Linux / more processor types / wasm32 compiler-target tracks. A code generator for another processor is Core; an app platform built around it is not. A port that changes Linux x86-64 verified bytes is also rejected |
| Third-party service integrations | Cloud, Discord, telemetry, billing, or other hosted services wired into the toolchain |
| Speculative syntax sugar | New surface syntax, editions, or macros that do not come with matched benchmarks or a soundness argument |

Open questions in the upstream README (effects systems, extra targets, package registries, FFI composition, and so on) are research topics. A patch that "starts" one of those as a product is an Extension unless it is a minimal, measured Core fix — or it is the multi-OS / wasm32 compiler-target work above.

## Hard gates

Every Core candidate must still pass these. Failure is `REJECT_POLICY` (or `NEEDS_TRUSTED_BASE_REVIEW` for the first item).

1. **Trusted base.** Any touch to AnTT kernels, proof logic, backend proofs, `x86-model`, `arm64-model`, or a new OS/kernel/ISA model (Windows, macOS, ARM64, wasm32, …) requires an **explicit soundness review** and a **written soundness justification** in the pull request. See [Trusted base paths](#trusted-base-paths). **Who may review.** A named human, or an AI agent that a maintainer has allowed to, once it has read the whole change and `ci` is green. The agent adds the label `reviewed` after the last push, which lets the train land the change. Processor models (`x86-model`, `arm64-model`, or a new OS, kernel or ISA model) still need Coop's own review. `rattle/logic` TCB changes for a wasm32 or other target are in this bucket.
2. **Apache-2.0 only.** Reject license changes, additional licenses on Core files, and Contributor License Agreements. Third-party code stays in existing `third_party/` trees with their notices. [`NOTICE`](NOTICE) and [`LICENSE`](LICENSE) remain the Anthropic Apache-2.0 grant plus listed third-party notices.
3. **Provenance.** Cherry-picks from `anthropics/rattle` or `openrattleorg/rattle` (or any other tree) must record upstream URL, commit SHA, original author, and what was changed after the pick.
4. **No unreviewed dependencies or build-time code execution.** New Cargo/Bazel dependencies, `build.rs` behavior, generative build steps, or downloaded toolchains need a human dependency review. AnTT already treat `[workspace.dependencies]` as an allowlist ([`antt/Cargo.toml`](antt/Cargo.toml)); do not bypass it.
5. **Matched benchmarks for performance or compile-time work.** PRs whose claim is speed must include before/after numbers on the same machine and command, and must show **no regression** on the complementary axis (compile-time PRs must not slow O3; runtime PRs must not blow up incremental compile). Commands should match [rattle/README.md](rattle/README.md) where possible (`rattle build --unproved`, bootstrap stages, or a named `bazel test`).

## Trusted base paths

These match [What is trusted](rattle/docs/THREAT_MODEL.md#what-is-trusted) and [AnTT's trusted base](antt/README.md#trusted-base). A PR that modifies any of them is `NEEDS_TRUSTED_BASE_REVIEW`, even if the rest is an obvious bugfix.

| Path | Why it is trusted |
|---|---|
| `antt/kernels/` | Fast and slow AnTT kernels (`judge`, `proved`) |
| `antt/crates/antt-core/`, `antt/crates/antt-elab/`, `antt/crates/antt-terms/`, `antt/crates/antt-native/`, `antt/crates/antt-values/`, `antt/crates/antt-appendvec/` | Core checker, elaborator, terms passed to the kernel, native extensions, values |
| `antt/Cargo.toml`, `antt/Cargo.lock` | Kernel dependency allowlist and lock |
| `rattle/logic/` | MIR semantics, program-logic definitions, theorem statements |
| `rattle/compiler/backend/refinement/` | Backend theorems (`IsCompiledFrom`) and the x86/Linux model embedding |
| `rattle/compiler/lemmas/` | Some definitions the compiler theorem is stated with |
| `rattle/compiler/lower/`, `rattle/compiler/elaborate/`, `rattle/compiler/syntax/`, `rattle/compiler/body/` | Front end: source to MIR and contract reading |
| `rattle/compiler/driver/`, `rattle/compiler/cli/`, `rattle/compiler/antt/`, `rattle/compiler/antt-facade/` | Driver, AnTT interface, writing the executable |
| `rattle/library/**/specs/` | Standard-library contracts (heap, aliasing, IO) |
| `rattle/bootstrap/`, `rattle/reference/`, `rattle/bootstrap.sh` | Bootstrap compiler and unverified `rattle` binary |
| `rattle/bazel/`, `rattle/MODULE.bazel`, `rattle/.bazelrc` | Build rules and caches |
| `x86-model/` | Processor and Linux process model |
| `arm64-model/` | ARM64 processor model |
| New OS / kernel / ISA models | A Windows, macOS, ARM64, wasm32, or other process/processor model is trusted the same way, even before it has a stable path in this table |

The borrow checker and proof generator are **not** trusted ([threat model](rattle/docs/THREAT_MODEL.md#what-is-trusted)): a bug there should fail a check, not prove `false`. Changes there can still be Core.

## Provenance of cherry-picks

Record in the commit body and the PR:

```
Provenance:
  source: anthropics/rattle | openrattleorg/rattle | <other>
  url: https://github.com/<org>/rattle/commit/<sha>
  sha: <full 40-character SHA>
  author: <original author>
  local-changes: <none | summary>
```

Do not rewrite authorship off the tree. Apache-2.0 already grants use; we still attribute.

## How a change gets in

1. Author classifies the PR (Core vs Extension) in the template.
2. AI reviewer applies [`.github/AI_REVIEWER_RULES.md`](.github/AI_REVIEWER_RULES.md) and posts one of `ACCEPT_CANDIDATE`, `NEEDS_TRUSTED_BASE_REVIEW`, `REJECT_EXTENSION`, `REJECT_POLICY`.
3. Hygiene CI always runs on GitHub-hosted `ubuntu-latest` (docs/rules, workflow YAML, Windows-incompatible filenames). Bazel tests and compiler proofs run on `battleship-16core` when the PR is not docs/CI-only **and** the event is a push to `main`, `workflow_dispatch`, or a same-repository PR. Public fork PRs never run on Battleship. Full `rattle/bootstrap.sh` runs via `workflow_dispatch` on Battleship.
4. The train or a human maintainer merges Core candidates. Trusted-base PRs need a written soundness justification and a review, by a person or an allowed agent ([Hard gates](#hard-gates), item 1). For processor models, the reviewer is Coop.
5. Extensions are closed with a pointer to this file. We do not keep a long backlog of out-of-scope work in this repository.

## CI commands

From `rattle/`, as in [rattle/README.md](rattle/README.md#testing) and [building from source](rattle/README.md#building-from-source):

```sh
./bootstrap.sh                                 # hours; 32 GiB RAM; result is build/rattle
bazel test --define checked=off //...          # tests and proofs of logic, library, examples
bazel test //compiler:proved //compiler:verdicts
```

Do not share AnTT or Bazel caches with untrusted jobs. Every CI job sets `ANTT_CACHE_DIR` and `XDG_CACHE_HOME` to explicit absolute directories under `${{ runner.temp }}` and deletes them on exit. Never set `ANTT_CACHE_DIR` to the empty string: `antt-cli` treats empty as unset and falls back to `$XDG_CACHE_HOME/antt` or `~/.cache/antt`. Bazel uses `--output_user_root` under the same per-job temp tree. Public fork PRs are not scheduled on `battleship-16core`.
