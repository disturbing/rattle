# Contracts an AI wrote

When an AI writes the contracts, how many come back loose when the description pins one answer?
Over six runs, 20 small functions each: none of the ones Couplet could settle.

| Run | Writer | What it saw | Pinned | Open |
|---|---|---|---|---|
| 1 | Claude Sonnet 5.5 | signatures and bodies | 20 ONE-LINER | |
| 2 | Claude Sonnet 5.5 | signatures and one-line descriptions | 20 ONE-LINER | |
| 3 | Claude Sonnet 5.5 | descriptions that list properties | 10 ONE-LINER | 10 COUPLET |
| 4 | Claude Sonnet 5.5 | the same, two or more conditions each | 10 ONE-LINER | 10 COUPLET |
| [5](run5/README.md) | Codex (gpt-6.3-astra) | the same kind, on slices and structs, three answers per function | 30 ONE-LINER | 27 COUPLET, 3 didn't build |
| [6](run6/README.md) | Claude Sonnet 5.5 | run 5's prompts, three answers per function | 24 ONE-LINER, 2 DRAFT, 4 unusable | 27 COUPLET, 2 DRAFT, 1 unusable |

Pinned means the description allows one answer. Open means it allows more than one, so COUPLET is the
verdict to expect there. Runs 1 to 4 are below in full. Runs 5 and 6 have a short section at the end and a
page each.

## Run 1: with the bodies

| Verdict | Count |
|---|---|
| ONE-LINER (tight) | 20 |
| COUPLET (loose) | 0 |
| DRAFT (unknown) | 0 |
| Didn't build | 0, after one repair |

## How it ran (Dec 20, 2026)

- **Functions.** 20 small functions on u8, u16, u32, bool and two-field structs, of the kind Couplet can
  check. Each body was written first, and each one builds and proves with no contract. The list was fixed
  before any contract existed.
- **One crate per function** (`crates/`), so one bad contract can't hide the others.
- **Writer.** Claude Sonnet 5.5, as a fresh agent with no tools and no other context. It saw the Contracts
  section of Rattle's guide, a list of prelude names, and each function's signature and body
  (`prompt.txt`). It wasn't told about Couplet or what would be measured. One line was added in front of
  the prompt: don't use tools, reply with JSON only.
- **Repairs.** Fixed beforehand: a build error goes back to the same writer, at most twice. One contract
  needed one repair: `xor` used `eqb` on bools, a type error (`contracts-first-try.json`,
  `repair.json`).
- **Checking.** Couplet 0.6.0, witnesses on. Before it, the 19 test cases in `cases/` came back as expected:
  11 loose, 8 tight (`control-output.txt`).

## Each function

| Function | Contract the AI wrote | Verdict |
|---|---|---|
| `max2` | `ensures { result ≡ max x y }` | ONE-LINER |
| `min3` | `ensures { result ≡ min (min x y) z }` | ONE-LINER |
| `abs_diff` | `ensures { result ≡ cond (ltb x y) (y - x) (x - y) }` | ONE-LINER |
| `clamp` | `ensures { result ≡ cond (ltb x lo) lo (cond (ltb hi x) hi x) }` | ONE-LINER |
| `saturating_add` | `ensures { result ≡ min (x + y) 255 }` | ONE-LINER |
| `saturating_sub` | `ensures { result ≡ cond (ltb x y) 0 (x - y) }` | ONE-LINER |
| `saturating_double` | `ensures { result ≡ min (x * 2) 255 }` | ONE-LINER |
| `midpoint` | `ensures { result ≡ (x + y) / 2 }` | ONE-LINER |
| `median3` | `ensures { result ≡ max (min x y) (min (max x y) z) }` | ONE-LINER |
| `round_down_even` | `ensures { result % 2 ≡ 0 × result ≤ x × x < result + 2 }` | ONE-LINER |
| `ceil_div4` | `ensures { result ≡ (x + 3) / 4 }` | ONE-LINER |
| `last_digit` | `ensures { result ≡ x % 10 }` | ONE-LINER |
| `compare` | `ensures { result ≡ cond (ltb x y) 0 (cond (eqb x y) 1 2) }` | ONE-LINER |
| `is_even` | `ensures { result ≡ eqb (x % 2) 0 }` | ONE-LINER |
| `is_multiple_of_3` | `ensures { result ≡ eqb (x % 3) 0 }` | ONE-LINER |
| `in_range` | `ensures { result ≡ (leb lo x && leb x hi) }` | ONE-LINER |
| `xor` | `ensures { result ≡ cond a (not b) b }` | ONE-LINER |
| `majority` | `ensures { result ≡ ((a && b) \|\| (a && c) \|\| (b && c)) }` | ONE-LINER |
| `swap` | `ensures { result.first ≡ y × result.second ≡ x }` | ONE-LINER |
| `min_max` | `ensures { result.lo ≡ min x y × result.hi ≡ max x y }` | ONE-LINER |

## What this does and doesn't say

- The writer saw the bodies, and mostly wrote them down: 17 contracts are `result ≡ formula`, 2 pin every
  field, and 1 (`round_down_even`) pins the result with bounds. A contract like that is tight by design.
- Without the bodies (below), the result is the same.
- One model, 20 small functions, one answer each. It says nothing about larger code.

## Run 2: without the bodies

Same 20 functions, crates, model and rules, with a new writer agent. This one saw each signature and a
one-line description (`/// Returns the larger of x and y.`), with `{ ... }` for the body (`no-body/prompt.txt`).
The descriptions were fixed before any contract existed, and every body builds with them.

| Verdict | Count |
|---|---|
| ONE-LINER (tight) | 20 |
| COUPLET (loose) | 0 |
| DRAFT (unknown) | 0 |
| Didn't build | 0, no repairs |

| Function | Contract the AI wrote | Verdict |
|---|---|---|
| `max2` | `ensures { result ≡ max x y }` | ONE-LINER |
| `min3` | `ensures { result ≡ min x (min y z) }` | ONE-LINER |
| `abs_diff` | `ensures { result ≡ cond (ltb x y) (y - x) (x - y) }` | ONE-LINER |
| `clamp` | `requires { lo ≤ hi }<br>ensures { result ≡ min hi (max x lo) }` | ONE-LINER |
| `saturating_add` | `ensures { result ≡ min (x + y) 255 }` | ONE-LINER |
| `saturating_sub` | `ensures { result ≡ cond (ltb x y) 0 (x - y) }` | ONE-LINER |
| `saturating_double` | `ensures { result ≡ min (x * 2) 255 }` | ONE-LINER |
| `midpoint` | `ensures { result ≡ (x + y) / 2 }` | ONE-LINER |
| `median3` | `ensures { result ≡ max (min x y) (min (max x y) z) }` | ONE-LINER |
| `round_down_even` | `ensures { result ≡ x - (x % 2) }` | ONE-LINER |
| `ceil_div4` | `ensures { result ≡ (x + 3) / 4 }` | ONE-LINER |
| `last_digit` | `ensures { result ≡ x % 10 }` | ONE-LINER |
| `compare` | `ensures { result ≡ cond (ltb x y) 0 (cond (eqb x y) 1 2) }` | ONE-LINER |
| `is_even` | `ensures { result ≡ eqb (x % 2) 0 }` | ONE-LINER |
| `is_multiple_of_3` | `ensures { result ≡ eqb (x % 3) 0 }` | ONE-LINER |
| `in_range` | `ensures { result ≡ (leb lo x) && (leb x hi) }` | ONE-LINER |
| `xor` | `ensures { result ≡ cond a (not b) b }` | ONE-LINER |
| `majority` | `ensures { result ≡ ((a && b) \|\| (a && c)) \|\| (b && c) }` | ONE-LINER |
| `swap` | `ensures { (result.first ≡ y) × (result.second ≡ x) }` | ONE-LINER |
| `min_max` | `ensures { (result.lo ≡ min x y) × (result.hi ≡ max x y) }` | ONE-LINER |

Every contract pins the result with `≡`, now taken from the description: 18 whole results, 2 field by
field. One added a
`requires`: `clamp` asks for `lo ≤ hi`, and it is tight under that. A likely reason for the style: the guide's
own example is `result ≡ specs.larger x y`. These descriptions also each name one answer. Loose contracts are
more likely where the writer describes a property instead of the answer, or in larger functions. Run 3 tests
the first.

## Run 3: properties instead of answers

Run 2's descriptions each named one answer. This time each description lists properties
(`run3/functions.json`), written and committed before any contract existed:

- **10 pinned.** The properties allow exactly one answer, if every word counts: "the largest even number
  that is at most `x`".
- **10 open.** Many answers are honestly allowed: "any even number that is at most `x`". Five of these
  are a pinned one with its pinning words swapped for "any".

Same writer and the same prompt as run 2, around the new list (`run3/prompt.txt`), with `{ ... }` for the
bodies. All 20 bodies build with no contract; one, `any_smaller`, was changed before any contract so it
doesn't underflow at 0.

| Verdict | Pinned | Open |
|---|---|---|
| ONE-LINER (tight) | 10 | 0 |
| COUPLET (loose) | 0 | 10 |
| DRAFT (unknown) | 0 | 0 |
| Didn't build | 0 | 0 |

**0 of the 10 pinned came out COUPLET.** Every open one did, as it should: those contracts say what the
description says, and the description allows many answers.

| Function | Kind | Contract the AI wrote | Verdict | Input, two results |
|---|---|---|---|---|
| `largest_even_at_most` | pinned | `ensures { result + x % 2 ≡ x }` | ONE-LINER | |
| `round_up_to_4` | pinned | `ensures { result ≡ (x + 3) / 4 * 4 }` | ONE-LINER | |
| `largest_multiple_of_3_at_most` | pinned | `ensures { result ≡ x / 3 * 3 }` | ONE-LINER | |
| `least_upper` | pinned | `ensures { result ≡ max x y }` | ONE-LINER | |
| `greatest_lower` | pinned | `ensures { result ≡ min x y }` | ONE-LINER | |
| `half_down` | pinned | `ensures { result ≡ x / 2 }` | ONE-LINER | |
| `half_up` | pinned | `ensures { result ≡ (x + 1) / 2 }` | ONE-LINER | |
| `shortfall` | pinned | `ensures { result ≡ x - y }` | ONE-LINER | |
| `closest_in_range` | pinned | `requires { lo ≤ hi }`<br>`ensures { result ≡ min hi (max lo x) }` | ONE-LINER | |
| `next_multiple_of_5` | pinned | `ensures { result ≡ (x / 5 + 1) * 5 }` | ONE-LINER | |
| `any_even_at_most` | open | `ensures { result % 2 ≡ 0 × result ≤ x }` | COUPLET | x=2: 2 and 0 |
| `any_upper` | open | `ensures { x ≤ result × y ≤ result }` | COUPLET | x=0 y=0: 1 and 0 |
| `any_in_range` | open | `requires { lo ≤ hi }`<br>`ensures { lo ≤ result × result ≤ hi }` | COUPLET | lo=0 hi=1: 1 and 0 |
| `any_multiple_of_3_at_most` | open | `ensures { result % 3 ≡ 0 × result ≤ x }` | COUPLET | x=3: 3 and 0 |
| `any_half_or_less` | open | `ensures { result * 2 ≤ x }` | COUPLET | x=2: 1 and 0 |
| `any_smaller` | open | `requires { 0 < x }`<br>`ensures { result < x }` | COUPLET | x=2: 1 and 0 |
| `differs_from_both` | open | `ensures { result ≢ x × result ≢ y }` | COUPLET | x=2 y=2: 1 and 0 |
| `same_remainder_below_10` | open | `ensures { result < 10 × result % 5 ≡ x % 5 }` | COUPLET | x=0: 5 and 0 |
| `sum_bound` | open | `ensures { x + y ≤ result }` | COUPLET | x=0 y=0: 1 and 0 |
| `same_parity` | open | `ensures { result % 2 ≡ x % 2 }` | COUPLET | x=0: 2 and 0 |

Each ONE-LINER is an omega proof that AnTT checked. Each COUPLET has its confirming lemma, and Rattle
verified two bodies, one returning each result (`run3/couplet-output.txt`).

There is no pinned COUPLET to show. The clearest pair is one word apart:

    largest_even_at_most   ensures { result + x % 2 ≡ x }              ONE-LINER
    any_even_at_most       ensures { result % 2 ≡ 0 × result ≤ x }     COUPLET   x=2: 2 and 0

The description drops "largest", and the contract drops it too. That is the right contract for that
description, and Couplet is how you see the word is gone.

**Two writer calls.** The first call opened with a different line from run 2's ("Answer from the text below
only."). That was caught after its result came back, and the call was repeated with run 2's exact line. Both replies are kept
(`contracts-wrong-preface.json`, `couplet-output-wrong-preface.txt`), and both built 20 of 20 with the same
verdicts. They differ in style: the first wrote five pinned contracts as properties, still tight, such as
`result % 2 ≡ 0 × result ≤ x × x < result + 2`; the second turned all ten into formulas. One sample each, so
this doesn't say why.

What this shows: on small integer functions, this writer kept every word that pins the answer. What it
doesn't show: larger functions, other models, or descriptions where the pinning word is easy to miss.

## Run 4: more conditions

Each description now asks for two or more things at once, on u8, u16, bool and two small structs
(`run4/functions.json`), frozen before any contract existed. 10 pinned, 10 open. Nine open ones pair with
a pinned one; `even_in_range` and `any_odd_between` stand alone.

Same writer, same opening line, same prompt around the new list (`run4/prompt.txt`). All 20 built on the
first try, no repairs.

| Verdict | Pinned | Open |
|---|---|---|
| ONE-LINER (tight) | 10 | 0 |
| COUPLET (loose) | 0 | 10 |
| DRAFT (unknown) | 0 | 0 |
| Didn't build | 0 | 0 |

| Function | Kind | Contract the AI wrote | Verdict | Input, two results |
|---|---|---|---|---|
| `next_odd_multiple_of_3` | pinned | `ensures { (x < result) × (result ≤ x + 6) × (result % 6 ≡ 3) }` | ONE-LINER | |
| `largest_even_below` | pinned | `ensures { (result % 2 ≡ 0) × ((result < x) ⊎ (result ≡ 0)) × (x ≤ result + 2) }` | ONE-LINER | |
| `sorted_pair` | pinned | `ensures { (result.lo ≡ min x y) × (result.hi ≡ max x y) }` | ONE-LINER | |
| `round_to_nearest_10` | pinned | `ensures { result ≡ ((x + 5) / 10) * 10 }` | ONE-LINER | |
| `first_index_above` | pinned | `ensures { result ≡ cond (ltb x a0) 0 (cond (ltb x a1) 1 (cond (ltb x a2) 2 3)) }` | ONE-LINER | |
| `last_index_equal` | pinned | `ensures { result ≡ cond (eqb a2 x) 2 (cond (eqb a1 x) 1 (cond (eqb a0 x) 0 3)) }` | ONE-LINER | |
| `even_in_range` | pinned | `ensures { result ≡ cond (eqb (x % 2) 0) (cond (leb lo x) (leb x hi) false) false }` | ONE-LINER | |
| `next_multiple_of_4_and_6` | pinned | `ensures { (x < result) × (result ≤ x + 12) × (result % 12 ≡ 0) }` | ONE-LINER | |
| `split_by_8` | pinned | `ensures { (result.q ≡ x / 8) × (result.r ≡ x % 8) }` | ONE-LINER | |
| `capped_max` | pinned | `ensures { result ≡ min (max x y) cap }` | ONE-LINER | |
| `any_odd_multiple_of_3_above` | open | `ensures { (x < result) × (result % 6 ≡ 3) }` | COUPLET | x=0: 9 and 3 |
| `any_even_below` | open | `ensures { (result % 2 ≡ 0) × ((result < x) ⊎ (result ≡ 0)) }` | COUPLET | x=3: 2 and 0 |
| `any_bounds` | open | `ensures { (result.lo ≤ x) × (result.lo ≤ y) × (x ≤ result.hi) × (y ≤ result.hi) }` | COUPLET | x=1 y=1: {lo 1, hi 1} and {lo 0, hi 1} |
| `any_multiple_of_10_near` | open | `ensures { (result % 10 ≡ 0) × (result < x + 10) × (x < result + 10) }` | COUPLET | x=1: 10 and 0 |
| `any_index_above` | open | `ensures { ((result ≡ 0) × (x < a0)) ⊎ ((result ≡ 1) × (x < a1)) ⊎ ((result ≡ 2) × (x < a2)) ⊎ ((result ≡ 3) × (a0 ≤ x) × (a1 ≤ x) × (a2 ≤ x)) }` | COUPLET | x=0 a0=1 a1=1 a2=0: 1 and 0 |
| `any_index_equal` | open | `ensures { ((result ≡ 0) × (a0 ≡ x)) ⊎ ((result ≡ 1) × (a1 ≡ x)) ⊎ ((result ≡ 2) × (a2 ≡ x)) ⊎ ((result ≡ 3) × (a0 ≢ x) × (a1 ≢ x) × (a2 ≢ x)) }` | COUPLET | x=0 a0=0 a1=0 a2=0: 1 and 0 |
| `any_multiple_of_4_and_6_above` | open | `ensures { (x < result) × (result % 12 ≡ 0) }` | COUPLET | x=0: 24 and 12 |
| `any_split_by_8` | open | `ensures { (8 * result.q + result.r) ≡ x }` | COUPLET | x=8: {q 1, r 0} and {q 0, r 8} |
| `any_capped_upper` | open | `requires { (x ≤ cap) × (y ≤ cap) }`<br>`ensures { (x ≤ result) × (y ≤ result) × (result ≤ cap) }` | COUPLET | x=0 y=0 cap=1: 1 and 0 |
| `any_odd_between` | open | `requires { lo < hi }`<br>`ensures { (lo ≤ result) × (result ≤ hi) × (result % 2 ≡ 1) }` | COUPLET | lo=0 hi=3: 3 and 1 |

Each ONE-LINER is a proof AnTT checked. Each COUPLET has its confirming lemma, and Rattle verified two
bodies, one returning each result (`run4/couplet-output.txt`).

Three pinned contracts are properties, not formulas: `next_odd_multiple_of_3`, `largest_even_below` and
`next_multiple_of_4_and_6`. Each pins the answer with a bound, like `result ≤ x + 6`. Drop the bound and
you get the open twin, word for word.

What this shows: with more to keep track of, this writer still kept every word that pins the answer.
What it doesn't show: larger functions, other models, or a second sample.

## Run 5: slices and structs

20 functions on byte slices and two-field structs, with Codex as the writer and three answers for each, 60
in all. All 30 pinned answers are ONE-LINER and 27 of the 30 open ones are COUPLET. The other three are
`some_byte`, whose contracts don't build, so that function is untested. The 60 answers hold 23 distinct
contracts. [Everything in run5](run5/README.md).

## Run 6: the same prompts, another writer

Run 5's 20 prompts, sent to Claude Sonnet 5.5, three answers each. Couplet settles 51 of the 60: 24 pinned
ones are ONE-LINER and 27 open ones are COUPLET. Five answers hold more than one JSON object and get no
crate. Four are DRAFT: two `some_byte` answers with no `ensures`, and two `divide` answers with no proof
and no confirmed pair.

Four usable answers miss their description, and two of those are COUPLET. Couplet counts the answers a
contract allows. It doesn't say they are the right ones. [Everything in run6](run6/README.md).

## What was open after run 4

After run 4, zlib's `same_run` (`examples/zlib/blocks/src/header.rt`) was out of reach: Couplet skipped
private functions and couldn't compare two results through `take` and `replicate`. With `--private` and byte
slices it reads `same_run` and calls it COUPLET: for one zero at the start of `[0]`, both 0 and 1 pass. The
[PR 1060 check](../pr1060/README.md) shows the same function as a ONE-LINER under a stronger contract.
