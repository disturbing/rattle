# Run 5: slices and structs, three samples each

Does the pattern from runs 1 to 4 hold on harder functions? If a description pins every part of the
result, is the contract tight? If it leaves room, is the contract loose?

## Results

The pattern holds for all 57 samples that build. All 30 pinned samples are ONE-LINER.
Of the 30 open samples, 27 are COUPLET.

The 60 samples are 23 distinct contracts, not 60. For 18 of the 20 functions, all three
samples are the same text. `some_prefix` has two versions and `some_byte` has three.
20 of the 23 got a verdict: 10 pinned, all ONE-LINER, and 10 open, all COUPLET.
The other 3 are the `some_byte` versions, and none of them builds.

So `some_byte` is untested, not a pass or a fail. Couplet had nothing to check.

Couplet `a6f32ea` checked all 60 crates, one at a time. AnTT proved uniqueness in 30 cases
and confirmed the two results below in 27. Rattle verified all 54 witness bodies.

- **Unusable answers** 0. All 60 answers produced crates.
- **Build failures** 3. Couplet reports these as DRAFT. The table counts them once as build failures.
- **Timeouts** 0 at the ten-minute limit. No retries.
- **Other DRAFTs** 0.
- **Description mismatches** 0 found by hand. I compared each answer’s input conditions and allowed
  results with the comment. For example, `compare` fixes both flags. In `flags`, an implication
  leaves each flag free when its condition is false.

### Where `some_byte` stops

The comment allows any byte in the slice. Samples 1 and 2 say that ruling out every position
would lead to a contradiction. A position past the end gives an empty slice, so only a real
byte can match `[ result ]`. Sample 3 asks for a matching index directly. I read all three
as asking for membership in the slice.

1. AnTT can’t infer the type of `0` in `0 ≡ 1`.
2. The contract uses `false ≡ true` instead. The default tactic can’t prove the return goal.
3. The parser rejects the binder in `∃ λ i → …`.

### Samples

A restart at 14:24 on Dec 21 interrupted `some_byte` sample 3 before it answered. The sampler
kept the 38 saved answers and used a fresh scratch folder for the remaining 22, including that
empty slot. All 60 transcripts match the frozen prompts. No writer ran a command.

For 18 of the 20 functions, all three answers are byte-for-byte identical. Only `some_byte`
and `some_prefix` vary. Each sample still gets its own check.

| Function | Label | Sample | Verdict | Input | Result 1 | Result 2 |
|---|---|---:|---|---|---|---|
| `first_byte` | pinned | 1 | ONE-LINER | — | — | — |
| `first_byte` | pinned | 2 | ONE-LINER | — | — | — |
| `first_byte` | pinned | 3 | ONE-LINER | — | — | — |
| `last_index` | pinned | 1 | ONE-LINER | — | — | — |
| `last_index` | pinned | 2 | ONE-LINER | — | — | — |
| `last_index` | pinned | 3 | ONE-LINER | — | — | — |
| `first_two` | pinned | 1 | ONE-LINER | — | — | — |
| `first_two` | pinned | 2 | ONE-LINER | — | — | — |
| `first_two` | pinned | 3 | ONE-LINER | — | — | — |
| `without_first` | pinned | 1 | ONE-LINER | — | — | — |
| `without_first` | pinned | 2 | ONE-LINER | — | — | — |
| `without_first` | pinned | 3 | ONE-LINER | — | — | — |
| `lengths` | pinned | 1 | ONE-LINER | — | — | — |
| `lengths` | pinned | 2 | ONE-LINER | — | — | — |
| `lengths` | pinned | 3 | ONE-LINER | — | — | — |
| `divide` | pinned | 1 | ONE-LINER | — | — | — |
| `divide` | pinned | 2 | ONE-LINER | — | — | — |
| `divide` | pinned | 3 | ONE-LINER | — | — | — |
| `compare` | pinned | 1 | ONE-LINER | — | — | — |
| `compare` | pinned | 2 | ONE-LINER | — | — | — |
| `compare` | pinned | 3 | ONE-LINER | — | — | — |
| `area` | pinned | 1 | ONE-LINER | — | — | — |
| `area` | pinned | 2 | ONE-LINER | — | — | — |
| `area` | pinned | 3 | ONE-LINER | — | — | — |
| `starts_with_zero` | pinned | 1 | ONE-LINER | — | — | — |
| `starts_with_zero` | pinned | 2 | ONE-LINER | — | — | — |
| `starts_with_zero` | pinned | 3 | ONE-LINER | — | — | — |
| `swapped` | pinned | 1 | ONE-LINER | — | — | — |
| `swapped` | pinned | 2 | ONE-LINER | — | — | — |
| `swapped` | pinned | 3 | ONE-LINER | — | — | — |
| `some_byte` | open | 1 | Build failed | — | — | — |
| `some_byte` | open | 2 | Build failed | — | — | — |
| `some_byte` | open | 3 | Build failed | — | — | — |
| `some_prefix` | open | 1 | COUPLET | `s = [0]` | `[]` | `[0]` |
| `some_prefix` | open | 2 | COUPLET | `s = [0]` | `[]` | `[0]` |
| `some_prefix` | open | 3 | COUPLET | `s = [0]` | `[]` | `[0]` |
| `some_index` | open | 1 | COUPLET | `s = [0, 1]` | `0` | `1` |
| `some_index` | open | 2 | COUPLET | `s = [0, 1]` | `0` | `1` |
| `some_index` | open | 3 | COUPLET | `s = [0, 1]` | `0` | `1` |
| `at_least_both` | open | 1 | COUPLET | `a = [], b = []` | `0` | `1` |
| `at_least_both` | open | 2 | COUPLET | `a = [], b = []` | `0` | `1` |
| `at_least_both` | open | 3 | COUPLET | `a = [], b = []` | `0` | `1` |
| `around` | open | 1 | COUPLET | `x = 1` | `{lo: 1, hi: 1}` | `{lo: 0, hi: 1}` |
| `around` | open | 2 | COUPLET | `x = 1` | `{lo: 1, hi: 1}` | `{lo: 0, hi: 1}` |
| `around` | open | 3 | COUPLET | `x = 1` | `{lo: 1, hi: 1}` | `{lo: 0, hi: 1}` |
| `flags` | open | 1 | COUPLET | `x = 0, y = 0` | `{less: false, more: false}` | `{less: false, more: true}` |
| `flags` | open | 2 | COUPLET | `x = 0, y = 0` | `{less: false, more: false}` | `{less: false, more: true}` |
| `flags` | open | 3 | COUPLET | `x = 0, y = 0` | `{less: false, more: false}` | `{less: false, more: true}` |
| `fits_inside` | open | 1 | COUPLET | `r = {w: 1, h: 0}` | `{w: 1, h: 0}` | `{w: 0, h: 0}` |
| `fits_inside` | open | 2 | COUPLET | `r = {w: 1, h: 0}` | `{w: 1, h: 0}` | `{w: 0, h: 0}` |
| `fits_inside` | open | 3 | COUPLET | `r = {w: 1, h: 0}` | `{w: 1, h: 0}` | `{w: 0, h: 0}` |
| `some_suffix` | open | 1 | COUPLET | `s = [0]` | `[]` | `[0]` |
| `some_suffix` | open | 2 | COUPLET | `s = [0]` | `[]` | `[0]` |
| `some_suffix` | open | 3 | COUPLET | `s = [0]` | `[]` | `[0]` |
| `at_most_length` | open | 1 | COUPLET | `s = [0]` | `0` | `1` |
| `at_most_length` | open | 2 | COUPLET | `s = [0]` | `0` | `1` |
| `at_most_length` | open | 3 | COUPLET | `s = [0]` | `0` | `1` |
| `wide` | open | 1 | COUPLET | `r = {w: 0, h: 0}` | `true` | `false` |
| `wide` | open | 2 | COUPLET | `r = {w: 0, h: 0}` | `true` | `false` |
| `wide` | open | 3 | COUPLET | `r = {w: 0, h: 0}` | `true` | `false` |

## Design (frozen before any contract was written)

- **Functions.** 20 in `functions.json`, with bodies that use byte slices and two-field structs. 10 are
  `pinned`: exactly one result for every valid input, covering a slice's length and every element and every
  field of a struct. Each one's `why` says why only one result fits. 10 are `open`: each one's `witness`
  names one input and two results the description allows.
- **Writer.** Codex (gpt-6.3-astra, reasoning high). One fresh session per sample, 3 samples per function,
  60 in total. Each runs in its own empty folder with `--ephemeral --ignore-user-config` and a read-only
  sandbox, and sees only `prompts/<name>.txt` on stdin: that function's doc comment and signature and the
  frozen writer prompt. Never the label, the reasons, the bodies or Couplet's output.
  Known gap: Codex always loads the user's global rules file (general working rules, nothing about
  Couplet, Rattle or this run). It can't be turned off without a separate Codex login.
- **A new writer.** Runs 1 to 4 used a Claude writer (Claude Sonnet 5.5). Run 5 uses Codex. If the pattern
  breaks here, run 5 alone can't say whether the harder functions or the new writer caused it. Run 6 uses a
  Claude writer with the same frozen prompts, to help separate the two.
- **No repairs.** Every raw answer is saved in `raw/` as written. Answers that aren't usable JSON, contracts
  that don't build, and contracts that don't match their description are counted on their own.
- **Checking.** Couplet **a6f32ea** (branch slice-search), with caching off, one crate at a time, and no other
  builds running.

## What changed in the writer prompt since run 4

`prompt-template.txt` is run 4's `prompt.txt` with these changes:
- First line added: "Do not use any tools. Answer from this message alone, and reply with the JSON only."
  Run 4 sent the same line in front of the prompt. Here it is part of the frozen text.
- One function per prompt instead of 20 at once.
- List names added to the prelude list: `length take drop ++ [] ∷`, and `[ x ]` for a one-element list.
  These are what Rattle's prelude exports for lists.
- Slice notes added: `usize` is a natural number, a parameter struct's fields read as `p.field`, and a
  `&[u8]` is a reference to a list of numbers, read as `s.now` for a parameter and `result.now` for a
  returned slice.

## Files

- `functions.json`: names, labels (`kind`), doc comments, signatures, bodies, reasons or witnesses.
  `body_requires` is only for checking that each body builds; writers never see it.
- `prompt-template.txt`, `prompts/`: the exact text each writer saw.
- `make.py`: writes the prompts and one crate per body or per answer.
- `sample.sh`: runs the 60 writer sessions.

## Pre-test of Couplet d1f6c4e (Dec 21, before the freeze)

Four throwaway functions outside the 20, checked one crate at a time with the 10-minute limit.

| Function | Returns | Expected | Got | Crate time |
|---|---|---|---|---|
| `nibbles` | struct | ONE-LINER | ONE-LINER, proved by omega | 138 s (crate `run5_pretest`) |
| `up_to_three` | slice | COUPLET | **DRAFT**: AnTT refused every confirming lemma | same crate |
| `halves` | struct | COUPLET | COUPLET at x=1, {a: 1, b: 0} and {a: 0, b: 1}; both bodies verified | 7 s (crate `run5_pretest2`) |
| `second_only` | slice | ONE-LINER | ONE-LINER, proved by grind | same crate |

The first try at 13:27 gave DRAFT for `nibbles` and `up_to_three`: "over the 10 minute limit". Those builds
sat in Bazel's queue behind other builds. The rerun above had nothing else building.

Why `up_to_three` is DRAFT: its contract is `requires { 3 ≤ length s.now }`, `ensures { length result.now ≤ 3 }`.
Couplet's candidate inputs for a slice were one byte long (`[0]`, `[1]`, `[255]`), and each confirming lemma
failed on `3 ≤ length [x]`. It never tried a slice long enough to meet the `requires`. So with this commit, a loose
contract on a function that needs a slice of two or more bytes can come back DRAFT instead of COUPLET.
Run 5 was stopped here.

**Correction, 2026-12-22.** The reason above is wrong about the lengths. Couplet also tried slices of 2, 8, 16
and 32 bytes. For each one, the two answers it tried were the empty slice and the whole input. The one-byte and
two-byte inputs are too short for `requires`, and from 8 bytes up the whole input is too long for `ensures`.
Commit a6f32ea adds a one-byte answer, and an input of three bytes.

**What happened next.** This pre-test found a limit in Couplet. The 20 functions were frozen first
(commit badfdb8), unchanged. Then Couplet was fixed, before any contract samples existed: commit a6f32ea
tries slices long enough to meet a literal length bound in `requires`, up to 96 bytes. Couplet had not been
run on any of the 20 functions at that point, and the fix names no function.

With a6f32ea, run alone (suite: 33/33 verdicts as expected, 0 unit or CLI failures, 246 of 246 builds ran the
prover with no cache hit):

| Function | Expected | Got | Crate time |
|---|---|---|---|
| `nibbles` | ONE-LINER | ONE-LINER, proved by omega | 130 s (crate `run5_pretest`) |
| `up_to_three` | COUPLET | COUPLET at s=[0, 0, 0], [] and [0]; both bodies verified | same crate |
| `halves` | COUPLET | COUPLET at x=1, {a: 1, b: 0} and {a: 0, b: 1}; both bodies verified | 8 s (crate `run5_pretest2`) |
| `second_only` | ONE-LINER | ONE-LINER, proved by grind | same crate |

Any other Couplet limit that run 5 shows is counted and reported, not fixed mid-run.
