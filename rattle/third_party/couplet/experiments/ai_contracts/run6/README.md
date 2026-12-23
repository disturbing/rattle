# Run 6

Does run 5’s pattern hold when Claude writes the contracts? Do pinned descriptions
get tight contracts and open descriptions get loose ones?

## Results

The pattern holds for all 51 answers Couplet can settle. All 24 pinned ones
are ONE-LINER. All 27 open ones are COUPLET. Run 5 settles 57 of 60.

**2 of the 27 COUPLETs don't match their description:** `some_byte` sample 3
and `wide` sample 1. Each allows an answer the description rules out. Couplet
checks how many answers a contract allows, not whether they're the right ones.
That leaves 49 samples with both a matching contract and a decisive verdict.

### Where the description and the contract part ways

I compare each answer’s input conditions and allowed results with the prompt
by hand. Four of the 55 usable answers miss the description.

- `some_byte` asks for a byte **in the slice**. Samples 1 and 2 require a
  nonempty slice and promise nothing about the result. Sample 3 promises
  `result < 256`. For `[0]`, both `0` and `1` pass. Only `0` is in the slice.
- `wide` sample 1 reverses the implication. The comment says a wide rectangle
  must return true. The contract says a true result requires a wide rectangle.
  At width 1 and height 0, it lets false through. At equal sides, it rules
  out true even though the comment allows it.

### What gets checked

- **5 unusable answers.** Each gives more than one JSON object with comments
  between them. I read the alternatives but keep the whole answer. Picking a
  correction would change the sample. The last versions describe the requested
  first byte, prefix or zero test. None of these five gets a crate.
- **0 build failures.** All 55 remaining answers build.
- **0 timeouts.** No retries.
- **4 DRAFTs.** The two `some_byte` answers without `ensures` give Couplet
  nothing to check. In `divide` samples 1 and 3, `x = quot * d + rem` and
  `rem < d` express division for nonzero `d`. Couplet finds neither a
  uniqueness proof nor a confirmed pair. Sample 2 uses `/` and `%` directly.
  AnTT checks its uniqueness proof.

The 55 usable answers give **28 distinct contracts**. I count each function
and its exact decoded clause text once. Parentheses count. Run 5 gives 23
by the same rule. Of the 28 here, 11 are ONE-LINER, 15 are COUPLET and
2 are DRAFT.

All 297 builds together run 594 RattleTheorem actions for the experiment
targets. All run locally with zero theorem cache hits. Bazel also reports
cache hits for other actions. AnTT checks 24 uniqueness proofs and 27
confirming lemmas. Rattle verifies all 54 witness bodies.

### All 60 answers

| Function | Label | Sample | Outcome | Proof, example or reason |
|---|---|---:|---|---|
| `first_byte` | pinned | 1 | Unusable | Multiple JSON objects |
| `first_byte` | pinned | 2 | Unusable | Multiple JSON objects |
| `first_byte` | pinned | 3 | ONE-LINER | grind |
| `last_index` | pinned | 1 | ONE-LINER | omega |
| `last_index` | pinned | 2 | ONE-LINER | omega |
| `last_index` | pinned | 3 | ONE-LINER | omega |
| `first_two` | pinned | 1 | ONE-LINER | grind |
| `first_two` | pinned | 2 | ONE-LINER | grind |
| `first_two` | pinned | 3 | ONE-LINER | grind |
| `without_first` | pinned | 1 | ONE-LINER | grind |
| `without_first` | pinned | 2 | ONE-LINER | grind |
| `without_first` | pinned | 3 | ONE-LINER | grind |
| `lengths` | pinned | 1 | ONE-LINER | omega |
| `lengths` | pinned | 2 | ONE-LINER | omega |
| `lengths` | pinned | 3 | ONE-LINER | omega |
| `divide` | pinned | 1 | DRAFT | No proof or confirmed pair |
| `divide` | pinned | 2 | ONE-LINER | omega |
| `divide` | pinned | 3 | DRAFT | No proof or confirmed pair |
| `compare` | pinned | 1 | ONE-LINER | grind (for bool) |
| `compare` | pinned | 2 | ONE-LINER | grind (for bool) |
| `compare` | pinned | 3 | ONE-LINER | grind (for bool) |
| `area` | pinned | 1 | ONE-LINER | omega |
| `area` | pinned | 2 | ONE-LINER | omega |
| `area` | pinned | 3 | ONE-LINER | omega |
| `starts_with_zero` | pinned | 1 | ONE-LINER | grind |
| `starts_with_zero` | pinned | 2 | Unusable | Multiple JSON objects |
| `starts_with_zero` | pinned | 3 | Unusable | Multiple JSON objects |
| `swapped` | pinned | 1 | ONE-LINER | omega |
| `swapped` | pinned | 2 | ONE-LINER | omega |
| `swapped` | pinned | 3 | ONE-LINER | omega |
| `some_byte` | open | 1 | DRAFT | No `ensures` |
| `some_byte` | open | 2 | DRAFT | No `ensures` |
| `some_byte` | open | 3 | COUPLET | `s = [0]` gives `0` or `1` |
| `some_prefix` | open | 1 | COUPLET | `s = [0]` gives `[]` or `[0]` |
| `some_prefix` | open | 2 | Unusable | Multiple JSON objects |
| `some_prefix` | open | 3 | COUPLET | `s = [0]` gives `[]` or `[0]` |
| `some_index` | open | 1 | COUPLET | `s = [0, 1]` gives `0` or `1` |
| `some_index` | open | 2 | COUPLET | `s = [0, 1]` gives `0` or `1` |
| `some_index` | open | 3 | COUPLET | `s = [0, 1]` gives `0` or `1` |
| `at_least_both` | open | 1 | COUPLET | `a = [], b = []` gives `0` or `1` |
| `at_least_both` | open | 2 | COUPLET | `a = [], b = []` gives `0` or `1` |
| `at_least_both` | open | 3 | COUPLET | `a = [], b = []` gives `0` or `1` |
| `around` | open | 1 | COUPLET | `x = 1` gives `{lo: 1, hi: 1}` or `{lo: 0, hi: 1}` |
| `around` | open | 2 | COUPLET | `x = 1` gives `{lo: 1, hi: 1}` or `{lo: 0, hi: 1}` |
| `around` | open | 3 | COUPLET | `x = 1` gives `{lo: 1, hi: 1}` or `{lo: 0, hi: 1}` |
| `flags` | open | 1 | COUPLET | `x = 0, y = 0` gives `{less: false, more: false}` or `{less: false, more: true}` |
| `flags` | open | 2 | COUPLET | `x = 0, y = 0` gives `{less: false, more: false}` or `{less: false, more: true}` |
| `flags` | open | 3 | COUPLET | `x = 0, y = 0` gives `{less: false, more: false}` or `{less: false, more: true}` |
| `fits_inside` | open | 1 | COUPLET | `r = {w: 1, h: 0}` gives `{w: 1, h: 0}` or `{w: 0, h: 0}` |
| `fits_inside` | open | 2 | COUPLET | `r = {w: 1, h: 0}` gives `{w: 1, h: 0}` or `{w: 0, h: 0}` |
| `fits_inside` | open | 3 | COUPLET | `r = {w: 1, h: 0}` gives `{w: 1, h: 0}` or `{w: 0, h: 0}` |
| `some_suffix` | open | 1 | COUPLET | `s = [0]` gives `[]` or `[0]` |
| `some_suffix` | open | 2 | COUPLET | `s = [0]` gives `[]` or `[0]` |
| `some_suffix` | open | 3 | COUPLET | `s = [0]` gives `[]` or `[0]` |
| `at_most_length` | open | 1 | COUPLET | `s = [0]` gives `0` or `1` |
| `at_most_length` | open | 2 | COUPLET | `s = [0]` gives `0` or `1` |
| `at_most_length` | open | 3 | COUPLET | `s = [0]` gives `0` or `1` |
| `wide` | open | 1 | COUPLET | `r = {w: 1, h: 0}` gives `true` or `false` |
| `wide` | open | 2 | COUPLET | `r = {w: 0, h: 0}` gives `true` or `false` |
| `wide` | open | 3 | COUPLET | `r = {w: 0, h: 0}` gives `true` or `false` |

### Run 5 and run 6

The same 20 prompts go to Codex in [run 5](../run5/) and Claude here.
Every function gets at least one decisive verdict in run 6. For `some_byte`,
the only one comes from a contract that misses the point of the function.

| Function | Label | Run 5 | Run 6 |
|---|---|---|---|
| `first_byte` | pinned | 3 ONE-LINER | 2 unusable, 1 ONE-LINER |
| `last_index` | pinned | 3 ONE-LINER | 3 ONE-LINER |
| `first_two` | pinned | 3 ONE-LINER | 3 ONE-LINER |
| `without_first` | pinned | 3 ONE-LINER | 3 ONE-LINER |
| `lengths` | pinned | 3 ONE-LINER | 3 ONE-LINER |
| `divide` | pinned | 3 ONE-LINER | 2 DRAFT, 1 ONE-LINER |
| `compare` | pinned | 3 ONE-LINER | 3 ONE-LINER |
| `area` | pinned | 3 ONE-LINER | 3 ONE-LINER |
| `starts_with_zero` | pinned | 3 ONE-LINER | 1 ONE-LINER, 2 unusable |
| `swapped` | pinned | 3 ONE-LINER | 3 ONE-LINER |
| `some_byte` | open | 3 build failures | 2 DRAFT, 1 COUPLET |
| `some_prefix` | open | 3 COUPLET | 2 COUPLET, 1 unusable |
| `some_index` | open | 3 COUPLET | 3 COUPLET |
| `at_least_both` | open | 3 COUPLET | 3 COUPLET |
| `around` | open | 3 COUPLET | 3 COUPLET |
| `flags` | open | 3 COUPLET | 3 COUPLET |
| `fits_inside` | open | 3 COUPLET | 3 COUPLET |
| `some_suffix` | open | 3 COUPLET | 3 COUPLET |
| `at_most_length` | open | 3 COUPLET | 3 COUPLET |
| `wide` | open | 3 COUPLET | 3 COUPLET |

## Design

Run 6 takes the same 20 functions, labels, bodies and prompts from run 5 at
`badfdb8`, including `some_byte`. Ten descriptions pin down the whole result.
Ten allow two results for at least one input. Each gets three fresh answers, 60 in all.

Claude Code 2.1.354 runs Claude Sonnet 5.5 (`claude-sonnet-5-5`). Effort stays
at the [documented default](https://code.claude.com/docs/en/model-config), medium.
Each session starts in a new empty folder outside Git. Only the frozen prompt
goes to standard input. The writer never sees the label, body or checks.

```bash
export ENABLE_CLAUDEAI_MCP_SERVERS=false CLAUDE_CODE_DISABLE_AUTO_MEMORY=1
timeout 600 claude -p --model claude-sonnet-5-5 --tools "" \
    --strict-mcp-config --no-session-persistence --output-format json \
    --setting-sources project,local --disable-slash-commands < "$prompt"
```

Two throwaway sessions confirm the model and zero tools. In the first, the
client still fetches a list of connectors. The second adds the connector switch
above and the debug log confirms it takes effect. We see no user instructions,
rules, auto-memory, user startup hooks, user plugins or user skills in the
writer context. The default system prompt remains. The client lists bundled
skills and runs built-in startup hooks. Neither probe reports seeing skill
instructions, hook text or MCP servers.

`sample.sh` checks the model for each answer and saves the final text exactly,
even if empty. Full JSON stays local. A usage limit pauses the run at that slot.
No repairs or second tries for bad answers.

## Checking

`make.py` pairs each usable answer with its frozen body. Couplet `a6f32ea`
checks one crate at a time, with caching off and no other builds running.
The limit is ten minutes. Each timeout gets one retry alone. We report both
attempts and check the execution logs for local RattleTheorem actions and cache hits.

ONE-LINER needs a uniqueness proof checked by AnTT. COUPLET needs a confirmed
lemma and two witness bodies verified by Rattle. We count unusable answers,
build failures, timeouts and other DRAFTs separately. We also compare each
contract with its description by hand.
