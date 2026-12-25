# The contract guard

`guard.py` answers one question: **what did this change in what a reviewer has to read?** It compares a
branch with its merge base, so that nobody, an agent included, can weaken a contract to make a proof pass
without it showing. It doesn't judge whether a contract is weak. It needs git and Python 3.9 or later, and
neither the compiler nor Bazel.

```sh
python3 -I rattle/tools/contract-guard/guard.py check          # HEAD against origin/main
python3 -I rattle/tools/contract-guard/guard.py file PATH...   # files as they are now, committed or not
```

## What it reports

It doesn't look for changed clauses. It compares everything except plain function bodies. A body is left
out only if it has no contract word, macro, attribute or nested item, and isn't a `const fn`'s.

These need an acknowledgement:

- A changed or removed clause, signature, attribute, ghost item or ghost field, and any other changed or
  removed item of a `.rt` or `.rs` file. In a file that already existed, a new item too, unless it is one of
  those listed below.
- A new `#[partial]` or `#[unconfined]`, and a new foreign or otherwise assumed function.
- A changed, removed or reordered definition in `specs/`, in `lemmas/`, or in any other `.antt` file that
  isn't a proof, `Allows.antt` included. A new definition if it is an instance, an operator, an import in an
  old file, or a name that unchanged text of its file uses.
- A new or changed `axiom` in any `.antt` file.
- A changed or removed rule of a BUILD file, and a new one that sets `proved`, `unproved`, `axioms` or
  another proof switch.
- Any change to a `.bzl` file, `.bazelrc`, `.github/`, `.claude/`, this folder, a symbolic link, and the
  other files that set what is built.
- Any change to a file that the guard can't read.

These are only listed: a new function, with its clauses, unless it is a `const fn` in an old file; a
function that moved with the same text and the same surroundings; a new module or inherent `impl` block
without attributes; what a new file declares, but for macros, trait impls and what is foreign or assumed; a
new definition or BUILD rule that can't change what is there.

## Acknowledging a change

Read the list. If each change is meant, a commit of the branch needs the line that the report prints, with
your reason in place of `REASON`:

```
Contract-Change: 0123456789abcdef the old bound let the index overflow
```

`git commit --allow-empty` can add it alone. The sixteen digits are of the exact list of changes, so the
line stops counting when anything in that list changes, and it survives a rebase. A line that the
base branch already has doesn't count. Each version of Python gives the same digits.

## The commit hook

It refuses a commit that leaves the branch with unacknowledged changes. It compares what is staged, so it
also sees what `sed` or a script edited. Install it once per clone; its worktrees share it. Look first, as
this replaces a `commit-msg` hook of your own:

```sh
hooks=$(git rev-parse --git-path hooks)
ls "$hooks/commit-msg" 2>/dev/null || install -m 755 rattle/tools/contract-guard/commit-msg "$hooks/commit-msg"
```

It compares with `origin/main`, so fetch that, or set `CONTRACT_GUARD_BASE`. It runs the base branch's copy
of the guard when that has one.

## An agent's hook after an edit

`guard.py edit-hook` shows an agent what the file that it has just edited now changes. It doesn't undo the
edit. It reads the hook input of Claude Code on stdin, and exits with 2, which shows stderr to the agent.
It isn't set up in the repository. To turn it on for yourself, put this in `.claude/settings.local.json`,
and don't commit that file:

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Edit|Write|NotebookEdit",
        "hooks": [
          {
            "type": "command",
            "command": "python3 -I \"$CLAUDE_PROJECT_DIR/rattle/tools/contract-guard/guard.py\" edit-hook"
          }
        ]
      }
    ]
  }
}
```

An edit made with a shell command isn't seen by this hook. The commit hook and CI see it. Another agent's
hook can run `guard.py file PATH`, which exits with 1 if the file needs an acknowledgement.

## In CI

The `contract-guard` job runs `check` on every pull request, forks too, and fails without the line. It
runs the base branch's copy of `guard.py`, so a pull request can't edit the guard that judges it. The pull
request that adds the guard has no such copy, so a person has to read that one.

It is a job of its own so that an unacknowledged change doesn't skip the other jobs: a reviewer can read
the report beside the proof results, and nobody has to acknowledge a change just to get it proved. Make
`contract-guard` a required check on `main`, or a red result can be merged.

## What it can't do

- Whoever can commit can write the line. The guard makes a change visible, and can't show who approved it.
- GitHub takes the workflow from the pull request, so a pull request can delete the step. Only a required
  review of `.github/` on `main` stops that. Nothing checks a push to `main`.
- It doesn't compare plain bodies. A function that never returns meets any `ensures`, unless it is total.
- It doesn't compare code that isn't Rattle or AnTT, such as AnTT's checker under `antt/crates/`, nor test
  scripts and expected output. A change to the compiler's plain bodies is also not listed. The compiler and
  the checker need review of the trusted base.
- A new spec definition with an ordinary name that the prelude has too is only listed, if its own file
  doesn't use the name and another file takes it in with `use *`.
- A move is judged by the text, the crate, the `mod` lines, the enclosing blocks, the imports and the
  namesakes in the two files. A name that resolves some other way isn't seen.
- `git commit --no-verify` skips the commit hook, and `--amend` lets it count the line of the commit that is
  being replaced. CI checks what is pushed.

## Working on the guard

```sh
python3 -I rattle/tools/contract-guard/test_guard.py   # about a minute
python3 -I rattle/tools/contract-guard/guard.py tree   # reads every tracked file, about a minute
```

`tree` fails if it can't read a tracked file that isn't in [`malformed.txt`](malformed.txt), which lists
test inputs that are malformed on purpose. CI runs neither command.
