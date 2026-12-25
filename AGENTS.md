# Working with this repository

This tree is the **d-rattle** caretaker fork of Anthropic Rattle (`disturbing/rattle`). Before sending or reviewing a change, read [CURATION.md](CURATION.md) and [`.github/AI_REVIEWER_RULES.md`](.github/AI_REVIEWER_RULES.md). Core Language work stays; Extensions (web apps, package managers, kitchen-sink ports) are rejected.

Rattle is a Rust-like language whose contracts and proofs are written in AnTT, a proof assistant. Neither is Rust, Lean or Agda, so read the matching skill before you write any.

| To write | Read |
|---|---|
| Rattle code, contracts or proofs (`.rt` files, `specs/`, `proofs/`) | [skills/rattle/SKILL.md](skills/rattle/SKILL.md), then the one below |
| AnTT definitions or proofs (`.antt` files) | [skills/antt/SKILL.md](skills/antt/SKILL.md) |

The compiler has to be [built from source](rattle/README.md#building-from-source) first, which takes hours. Check for `rattle/build/rattle` before you start that.

## How changes land

- `main` takes a pull request only after its check `ci` has passed. That check is light, and takes about 10 minutes, or about an hour if the change touches `antt/`.
- [`full.yml`](.github/workflows/full.yml) then runs every test and proof on `main`, which takes about 3 hours after a change of the compiler. **Don't cancel its runs, even to make room for a newer commit.** Two runs never test at once, and of those that wait, only the newest stays. While each merge cancels the last run, `main` never gets a result, and nothing says which change broke it.
- If a full run fails, fix that first. The next one needs the fix too.
