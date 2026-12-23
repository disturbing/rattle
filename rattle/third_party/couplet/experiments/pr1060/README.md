# Open Rattle PR 1060

[PR 1060](https://github.com/openrattleorg/rattle/pull/1060) adds one promise to each of zlib's match helpers:
a match shorter than its limit stops at a byte that differs. How many answers does each contract allow now?

Checked at commit `94c52aa265710ac71d6eef4ee15cd14beba128df`.

## Results

| Function | Before | After | What decided it |
|---|---|---|---|
| `equal_bytes` | COUPLET | ONE-LINER | proof attempt 1 |
| `match8` | COUPLET | ONE-LINER | `grind`, no help needed |
| `match16` | COUPLET | ONE-LINER | proof attempt 1 |
| `match32` | COUPLET | ONE-LINER | proof attempt 1 |
| `extend_match` | COUPLET | ONE-LINER | proof attempt 1 |
| `header::same_run` | COUPLET | ONE-LINER | proof attempt 1 |
| `match_about` | COUPLET | COUPLET | 32 zeroes, `a = b = most = 0`: both 0 and 1 pass |

Before is a fresh run on `examples/zlib/bytes` and `examples/zlib/blocks`. It agrees with
[the zlib ledger](../../examples/zlib.ledger.json), where these seven were accepted as loose.
Neither run used that ledger, so these are the raw verdicts.

Every ONE-LINER has a proof AnTT checked. For the COUPLET, AnTT confirmed the pair and Rattle verified
a body returning each answer. In that pair, both answers are at or above `most`.

Without attempts, only `match8` and `match_about` get a verdict. The other five are DRAFT.
The hint they needed is `get_or-take`: a byte inside a matching prefix is a matching byte. `same_run` also
takes two rule sets from Rattle's libraries. One attempt each, all accepted first time. They are in
[attempts](attempts).

The other verdicts didn't move. `load16`, `load32`, `load64` and `header::run_extra` are ONE-LINER.
`block::used` and `lengths::bucket` are COUPLET. Everything else is DRAFT: Couplet can't read it,
except `codes::reversed`, which it reads and can't settle.

## What match_about still pins down

`match_about` may run past `most`, and there the contract lets it stop anywhere it still matches.
Below `most` it has no choice. For any two answers `r` and `s` the contract allows, AnTT proves:

- `min r most ≡ min s most`
- `most ≤ r → most ≤ s`

So a caller that only asks "did it reach `most`?" gets one answer. The proofs are in
[match_about.antt](match_about.antt). They start from the uniqueness lemma Couplet writes, on the
contract Rattle generates. Only the goal, the proof and two import lines change.

The old contract doesn't promise this. The same proof of the second goal
([old_decision.antt](old_decision.antt)) is refused:

```
error: list a lemma about the terms that it did not look into — `grind` found no proof.
```

A refused proof alone doesn't show the claim is false. [old_pair.antt](old_pair.antt) does: at 96 zeroes,
`a = b = 0` and `most = 64`, the old contract accepts both 0 and 64. One is below `most`, one reaches it.

That took three builds: one passed with both goals, one was refused, one passed with the pair.

## What was built with what

- The two crates come from the PR, unchanged, and both prove. Everything under them is from a checkout of
  `anthropics/rattle` at `3237c1496bb7566637d2bacf51c67d8c984d4e56`: the compiler, AnTT, `library` and the
  rest of zlib. The PR's `examples/zlib/format`, `lemmas` and `common` are the same files. Its
  `library/core`, `library/std`, compiler and AnTT are not all the same.
- `blocks` depends on `//examples/zlib/bytes`, so it was built against the old `bytes` contracts.
  It uses only `put` and `store64` from there, and the PR changes neither. `header.rt`, where `same_run`
  lives, uses nothing from `bytes`.

## Run it

`<rattle>` is a built Rattle checkout, `<pr>` a clone with the PR checked out, and `<couplet>` a copy of
this repo in `<rattle>/rattle/playground/`.

```bash
cp -rL <pr>/rattle/examples/zlib/bytes  <rattle>/rattle/playground/pr1060_bytes
cp -rL <pr>/rattle/examples/zlib/blocks <rattle>/rattle/playground/pr1060_blocks
cd <couplet>
export COUPLET_ATTEMPTS=$PWD/experiments/pr1060/attempts
./couplet check --private --no-fail --json playground/pr1060_bytes
./couplet check --private --no-fail --json playground/pr1060_blocks
unset COUPLET_ATTEMPTS
./couplet check --private --no-fail --json examples/zlib/bytes
./couplet check --private --no-fail --json examples/zlib/blocks
```

Keep those folder names: Couplet finds an attempt by its crate's path.

For a lemma file, copy `pr1060_bytes` into `<couplet>/work/lemma` (for the two `old_` files, copy
`examples/zlib/bytes` instead). Then:

```bash
sed -i '1i pub mod Couplet' work/lemma/proofs/Lib.antt
cp experiments/pr1060/match_about.antt work/lemma/proofs/Couplet.antt
cd <rattle>/rattle
bazel build --check_visibility=false //playground/<couplet>/work/lemma:bytes
```

I ran the two PR crates and the lemma files twice. The second time used a new folder with caching off for
every crate copy: all 50 theorem actions ran, none came from a cache, and every verdict, witness and refusal
matched the first pass. The Before runs weren't repeated.

## Limits

- The two extra lemmas cover one comparison, against `most`. They say nothing about every caller,
  or about the whole compressor.
- One answer isn't the right answer. Couplet counts the results a contract allows.
- Uniqueness says at most one answer passes, not that one always exists.
- This wasn't built with the PR's own compiler and libraries.
