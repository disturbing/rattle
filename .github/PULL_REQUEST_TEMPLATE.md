## Summary

<!-- What does this change, and why is it Core Language rather than an Extension? -->

## Classification

This pull request is:

- [ ] **Core Language** (compiler correctness, AnTT/soundness, compile-time, O3/runtime, security, minimal stdlib, CI/reproducible builds, multi-OS host/cross-target, another processor type, or wasm32 compiler target)
- [ ] **Extension** (I have read [CURATION.md](../CURATION.md) and understand Extensions are rejected here)

AI reviewers: follow [`.github/AI_REVIEWER_RULES.md`](./AI_REVIEWER_RULES.md). Primary verdict must be one of `ACCEPT_CANDIDATE`, `NEEDS_TRUSTED_BASE_REVIEW`, `REJECT_EXTENSION`, `REJECT_POLICY`.

## Hard gates

- [ ] **Trusted base.** I have listed every touched path under `antt/kernels/`, AnTT core crates, `rattle/logic/`, `rattle/compiler/backend/refinement/`, front end/driver, stdlib `specs/`, `rattle/bootstrap/`, `rattle/bazel/`, `x86-model/`, or `arm64-model/`. If any: a written soundness justification is below, and this needs a review as [CURATION.md](../CURATION.md#hard-gates) says.
- [ ] **Apache-2.0.** No license change, no CLA, no new inbound license on Core files.
- [ ] **Provenance.** Cherry-picks from `anthropics/rattle` or `openrattleorg/rattle` record URL, full SHA, original author, and local follow-up changes (or this is original work).
- [ ] **Dependencies.** No new Cargo/Bazel dependency, `build.rs`, or build-time code execution unless a human dependency review is recorded below.
- [ ] **Benchmarks.** If this claims compile-time or runtime improvement: matched before/after numbers on the same command, and no regression on the other axis.

### Trusted-base / soundness justification

<!-- Required if you touched the trusted base. Otherwise write "none". -->

### Provenance

```
source: none | anthropics/rattle | openrattleorg/rattle | other
url:
sha:
author:
local-changes:
```

### Benchmarks

<!-- Command, machine class, before, after. Or "not a performance PR". -->

## Tests

- [ ] Docs/rules only (hygiene CI is enough)
- [ ] `bazel test --define checked=off //...` from `rattle/` (or a named subset; say which)
- [ ] `bazel test //compiler:proved //compiler:verdicts`
- [ ] `./bootstrap.sh` (workflow_dispatch / full bootstrap)

## Checklist

- [ ] I read [CURATION.md](../CURATION.md). This is not a web app, `stack/`, `cargo-rattle`, package manager, UI/GPU/game framework, kitchen-sink port, service integration, or speculative syntax sugar.
- [ ] I did not share AnTT or Bazel caches with untrusted jobs.
- [ ] Contracts were not weakened to obtain a green build.
