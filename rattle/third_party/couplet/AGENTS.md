# Couplet: rules for working in this repo

CLAUDE.md has these same rules for Claude Code. Keep the two files in sync: change one, change the other.

If there is a HANDOFF.md, read it first. It stays out of git and holds the current work and a few more rules.

## What Couplet is
A spec-strength checker for Anthropic's Rattle. For each function it asks: can two different results both satisfy the ensures contract for the same input? Verdicts: ONE-LINER (tight), COUPLET (loose), DRAFT (unknown), WRITER'S BLOCK (impossible), FREE VERSE (accepted loose), REVISED (accepted contract changed).

## Never
- Never push. Never force-push. Never commit directly to main.
- Never claim ONE-LINER without a proof AnTT checked, or COUPLET without the confirming lemma.
- Never put secrets, local paths, or personal info in commits. One exception: the credit line at the end of
  README.md. Don't add the owner's name anywhere else.

## Every change
1. Work on a branch named for the change (e.g. bool-results, structs).
2. Commit as you go; messy is fine on the branch.
3. When the change is done, run the test cases and show me the results table.
4. Then prepare it for review: squash the branch into one commit with a short, plain message in present tense, like "Read structs made of numbers". No "wip", no "fixed stuff".
5. Show me: the commit message, `git diff main --stat`, and a 3-line summary of what changed and what was tested.
6. Stop. I review. I merge and push myself.

Experiments keep their freeze commit separate; don't squash it.

After every step, update HANDOFF.md: what's done, what's in progress, the exact next command, open questions. Another agent must be able to resume from it alone.

## Releases
When I say "release X.Y": update CHANGELOG.md with a short human note (what Couplet can now check, what it found, what it can't do yet), bump the version, tag vX.Y, and show me everything before I push.
