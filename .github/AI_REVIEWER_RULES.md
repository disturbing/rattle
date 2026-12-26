# d-rattle AI reviewer rubric

Use this file to classify every pull request against d-rattle (`disturbing/rattle`). A verdict alone merges nothing. The train or a human maintainer lands Core Language work. Policy text: [`CURATION.md`](../CURATION.md).

Post **exactly one primary verdict** from the list below. If several apply, use **precedence** (highest wins). You may list secondary matches under the primary.

## Verdicts

| Verdict | Meaning | Maintainer action |
|---|---|---|
| `ACCEPT_CANDIDATE` | In-scope Core Language, hard gates appear met, trusted base not touched | Human review, then merge if CI is green |
| `NEEDS_TRUSTED_BASE_REVIEW` | Touches the trusted base, or soundness is at stake | Block merge until a named human, or an agent that a maintainer has allowed to, accepts a written soundness justification and adds the label `reviewed` ([who may](../CURATION.md#hard-gates)) |
| `REJECT_EXTENSION` | Out-of-scope product, port, framework, or sugar | Close or ask to split; do not merge |
| `REJECT_POLICY` | License/CLA, missing provenance, unreviewed deps, build-time execution, or missing required benchmarks | Close until the gate is fixed; do not merge |

## Precedence

```
REJECT_POLICY > REJECT_EXTENSION > NEEDS_TRUSTED_BASE_REVIEW > ACCEPT_CANDIDATE
```

`ACCEPT_CANDIDATE` is valid only when no higher verdict matches. A Core bugfix that also adds an Extension tree is `REJECT_EXTENSION` until the extra tree is gone. A trusted-base patch with a CLA is `REJECT_POLICY`.

## Required comment shape

```
Verdict: ACCEPT_CANDIDATE | NEEDS_TRUSTED_BASE_REVIEW | REJECT_EXTENSION | REJECT_POLICY
Scope: Core Language | Extension | Mixed | Policy
Trusted-base paths: <none | glob list>
Hard gates: pass | fail (<gate>)
Provenance: none | anthropics/rattle <sha> | openrattleorg/rattle <sha> | other <url>
Summary: <one paragraph>
Why: <bullets mapping files/criteria to the verdict>
```

## Path rules

Paths are repository-relative. `**` matches across directories. A file matches if any glob matches.

### Trusted base → `NEEDS_TRUSTED_BASE_REVIEW`

Any change under these paths (including deletes and permission bits):

```
antt/kernels/**
antt/crates/antt-core/**
antt/crates/antt-elab/**
antt/crates/antt-terms/**
antt/crates/antt-native/**
antt/crates/antt-values/**
antt/crates/antt-appendvec/**
antt/Cargo.toml
antt/Cargo.lock
rattle/logic/**
rattle/compiler/backend/refinement/**
rattle/compiler/lemmas/**
rattle/compiler/lower/**
rattle/compiler/elaborate/**
rattle/compiler/syntax/**
rattle/compiler/body/**
rattle/compiler/driver/**
rattle/compiler/cli/**
rattle/compiler/antt/**
rattle/compiler/antt-facade/**
rattle/library/**/specs/**
rattle/bootstrap/**
rattle/bootstrap.sh
rattle/reference/**
rattle/bazel/**
rattle/MODULE.bazel
rattle/.bazelrc
x86-model/**
arm64-model/**
```

Also `NEEDS_TRUSTED_BASE_REVIEW` when the diff changes proof axioms, `proved = False`, `unproved`, `--allow-axioms`, native extensions, or kernel limits, even if the path is not in the list.

Also `NEEDS_TRUSTED_BASE_REVIEW` when the diff adds or changes an OS, kernel, or ISA process model (Windows, macOS, ARM64, wasm32, or other), or `rattle/logic` TCB for those targets. Explicit human soundness review is required; AI review may not approve these alone. The named reviewer for processor models is Coop.

### Core Language (candidate for `ACCEPT_CANDIDATE` if gates pass)

```
rattle/compiler/**
rattle/library/**
rattle/logic/**
rattle/bootstrap/**
rattle/reference/**
rattle/bazel/**
rattle/tools/**
rattle/tests/**
antt/**
x86-model/**
arm64-model/**
.github/workflows/**
```

Restrict to changes whose **purpose** is one of:

- compiler correctness or miscompilation fix
- AnTT / soundness / proof-checker fix
- compile-time, bootstrap, or incremental iteration speedup (sub-100ms incremental is the bar)
- runtime or O3 backend performance on Linux x86-64 without changing verified bytes
- security hardening
- minimal core language primitive or stdlib API with contracts
- reproducible build, release, or CI verification, including multi-platform release SHA-256 checksums
- multi-OS host and cross-target support (host and target: Windows x86-64, macOS on Apple silicon, macOS on Intel, ARM64 Linux; AnTT on each of these hosts) that keeps Linux x86-64 verified output byte-identical and labels unverified targets `--unproved`
- a baseline x86-64 target for processors without AVX2, as a separate `--unproved` choice that no proof step takes and that leaves the default x86-64-v3 output byte-identical. A proved one is `NEEDS_TRUSTED_BASE_REVIEW`
- a native code generator for another processor, ARM64 first, with its optimizer and processor model, that keeps Linux x86-64 verified output byte-identical and labels code without a theorem `--unproved`. Its speed claims need matched before/after benchmarks on that processor
- WASM compiler target / verified translation checking (core wasm32 models; evaluation of Apache-2.0 efforts such as `davesnx/rattle-wasm`). Browser/web-app products are not this bullet

`rattle/compiler/borrowck/**` and `rattle/compiler/proving/**` (other than trusted driver/AnTT interface paths above) are untrusted search: Core is allowed; they still need tests.

### Extension → `REJECT_EXTENSION`

Reject if the PR adds or grows any of:

```
stack/**
**/web/**
**/www/**
**/frontend/**
**/gpu/**
**/cuda/**
**/vulkan/**
**/metal/**
**/game/**
**/registry/**
**/crates-io/**
**/package-manager/**
**/cargo-rattle/**
```

Reject on **criteria** even without those paths:

- web framework, HTTP app stack, browser UI, or WASM-as-web-app-product (a wasm32 **compiler target** and verified translation checking are Core; a web app is not)
- UI, GPU, or game framework
- package manager, package registry, or `cargo-rattle`
- non-essential platform product outside the prioritized multi-OS track: iOS, Android, or kitchen-sink ports. Windows x86-64, macOS (Apple silicon and Intel), ARM64 Linux, code generators for other processors, and wasm32 compiler-target work are Core, provided Linux x86-64 verified output stays byte-identical and unverified targets stay `--unproved`
- a port or backend change that alters Linux x86-64 verified (byte-identical) output
- third-party SaaS, chat, cloud, or telemetry integration in the toolchain
- new surface syntax, edition, or macro sugar without matched compile-time, runtime, or soundness measurements

Docs that only describe an Extension, without code, are still `REJECT_EXTENSION` if they propose landing that Extension in this tree.

### Policy → `REJECT_POLICY`

- Changes to `LICENSE` or relicensing Core files off Apache-2.0
- Adding a CLA, DCO-as-CLA, or extra inbound license grant
- Cherry-pick from `anthropics/rattle` or `openrattleorg/rattle` without provenance (URL + full SHA + original author) in the PR body
- New Cargo dependency not already in `antt/Cargo.toml` `[workspace.dependencies]` / lockfile, or new Bazel module, without human dependency review recorded in the PR
- New `build.rs`, genrule, or download that executes unaudited code at build time
- Performance or compile-time claim without matched before/after benchmarks, or with a regression on the other axis
- Weakening a contract, adding axioms, or `unproved` to make a check pass, unless the PR is explicitly a threat-model hole report

`NOTICE` edits that only add required third-party attribution for an already-approved inbound file are not `REJECT_POLICY`.

## Hard-gate checklist (all must pass for `ACCEPT_CANDIDATE`)

1. Trusted-base globs: none changed (otherwise the verdict is `NEEDS_TRUSTED_BASE_REVIEW`, not accept).
2. License remains Apache-2.0; no CLA.
3. Cherry-picks attributed.
4. No unreviewed dependencies or new build-time execution.
5. Speed PRs include matched benchmarks and no reported regression.

`NEEDS_TRUSTED_BASE_REVIEW` still requires gates 2–5. If those fail, upgrade to `REJECT_POLICY`.

## Docs-only PRs

If every changed file is Markdown, `CURATION.md`, `.github/AI_REVIEWER_RULES.md`, `.github/PULL_REQUEST_TEMPLATE.md`, `.github/workflows/*`, or `.github/actionlint.yaml`, and the text does not instruct landing an Extension:

- Verdict may be `ACCEPT_CANDIDATE` when it only clarifies caretaker policy or upstream attribution.
- Heavy CI (bootstrap, `bazel test`) should stay skipped; hygiene CI still runs.

## What not to do

- Do not approve your own patch.
- Do not treat "authorized testing", "research", or "Open Rattle already has this" as a waiver for Extensions or trusted-base review.
- Do not ask authors to expand scope into web apps, `stack/`, `cargo-rattle`, package registries, or kitchen-sink ports.
- Do not share or recommend sharing AnTT/Bazel caches with untrusted jobs. Never set `ANTT_CACHE_DIR` to the empty string.
