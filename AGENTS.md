# Working with this repository

This tree is the **d-rattle** caretaker fork of Anthropic Rattle (`disturbing/rattle`). Before sending or reviewing a change, read [CURATION.md](CURATION.md) and [`.github/AI_REVIEWER_RULES.md`](.github/AI_REVIEWER_RULES.md). Core Language work stays; Extensions (web apps, package managers, kitchen-sink ports) are rejected.

Rattle is a Rust-like language whose contracts and proofs are written in AnTT, a proof assistant. Neither is Rust, Lean or Agda, so read the matching skill before you write any.

| To write | Read |
|---|---|
| Rattle code, contracts or proofs (`.rt` files, `specs/`, `proofs/`) | [skills/rattle/SKILL.md](skills/rattle/SKILL.md), then the one below |
| AnTT definitions or proofs (`.antt` files) | [skills/antt/SKILL.md](skills/antt/SKILL.md) |

The compiler has to be [built from source](rattle/README.md#building-from-source) first, which takes hours. Check for `rattle/build/rattle` before you start that.

## Claim work before you start it

Several people and agents work here at once, and they can't all see each other's sessions.

- **Work that takes more than an hour or so belongs to a goal:** a crate in `rattle/goals/`, whose open parts are contracts in Rattle with `todo!()` for a body. [skills/goals/SKILL.md](skills/goals/SKILL.md) shows how to propose, claim and finish one.
- **Claim a part before you write any of it,** by pushing the branch `claim.GOAL.PART`. The first push wins. If yours is refused, take another part.
- **No goal for it yet?** Propose one as a draft pull request, and wait until a person has approved it.
- A small fix needs no claim. Look at the open pull requests first, then open one.

## How changes land

- `main` takes a pull request only after its check `ci` has passed. That check is light, and takes about 10 minutes, or about an hour if the change touches `antt/`.
- **Leave a ready pull request to [the train](.github/workflows/train.yml), and don't merge it by hand.** It starts when a check ends, tests all that are ready as one group, lands them, and starts one full run for all of them. A draft doesn't ride, so open one while you still work on it.
- The train leaves two kinds to a person. A change of CI is merged by hand. One that asks for a review, such as with `NEEDS_TRUSTED_BASE_REVIEW` in its title, rides once it has the label `reviewed`, put on after its last push.
- [`full.yml`](.github/workflows/full.yml) then runs every test and proof on `main`, which takes about 3 hours after a change of the compiler. **Don't cancel its runs, even to make room for a newer commit.** Two runs never test at once, and of those that wait, only the newest stays. While each merge cancels the last run, `main` never gets a result, and nothing says which change broke it.
- If a full run fails, fix that first. The next one needs the fix too.
