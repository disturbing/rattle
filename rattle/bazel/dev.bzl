# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""Rechecks one crate as its author edits it: `bazel run //PACKAGE:NAME.dev`.

A build proves a crate afresh after any edit. This keeps antt's cache between runs, so antt skips most of
what hasn't changed. No build reads what it writes, so no verdict rests on that cache.
It is a trial, so it doesn't link the proofs, check the starts of statics or assemble machine code.
Its arguments go to the theorem step, such as `--only PREFIX`.

Asked to, it first runs the `questions` step, which warns of a contract that says nothing. That step asks the
contracts alone, so a body and its proof can wait. It isn't run unasked, since it would slow each edit of a body,
which can't change its answers. `RATTLE_DEV_WEAK_CONTRACTS` may be `on`, `only`, which runs no trial, `explain`,
which also writes each question into a file, or `off`, which doesn't say that nothing was asked.
`--deny-weak-contracts` asks too, and stops before the trial if a contract is weak or a question failed. `--only`
chooses the questions' functions as well. `RATTLE_DEV_ASK=FILE` asks one such file.
"""

load(":proofs.bzl", "ProofInfo", "antt_name", "axiom_words", "contracts_below", "crate_name", "crate_words", "limits_for", "logic_for", "questions_words", "read_by_contracts", "selection")

# The state lies beside the script, so `bazel clean` removes it. Only one check may use a cache at a time.
_SCRIPT = """#!/bin/bash
set -eu
state=${{RATTLE_DEV_STATE:-$0.state}}
mkdir -p "$state"
exec 9> "$state/lock"
flock 9

# A step with an axiom refuses its own file of a module that the logic has now.
cmp -s {hashes} "$state/logic" || {{ rm -rf "$state/theorem.cache" "$state/questions.cache"; cat {hashes} > "$state/logic"; }}

# ask OPTION...: the `questions` step, whose cache is apart from the theorem's.
ask() {{
  ./{rattle} questions --threads "$(nproc)" "$@" --untracked --output "$state/questions" {asked} {root}
}}

if [ -n "${{RATTLE_DEV_ASK:-}}" ]; then
  file=$RATTLE_DEV_ASK
  [[ $file = /* ]] || file=${{BUILD_WORKING_DIRECTORY:-$PWD}}/$file
  ask --ask "$file"
  exit
fi

mode=${{RATTLE_DEV_WEAK_CONTRACTS:-}}
case $mode in
  "" | off | on | explain | only) ;;
  *) echo "RATTLE_DEV_WEAK_CONTRACTS is off, on, explain or only, not $mode" >&2 && exit 1 ;;
esac

# `--only` chooses the questions' functions as it does the theorem's. Only the questions can be denied.
asking=() trying=() previous= deny=
for word in "$@"; do
  if [ "$word" = --deny-weak-contracts ]; then
    asking+=("$word")
    deny=yes
  else
    trying+=("$word")
    [ "$previous" != --only ] || asking+=(--only "$word")
  fi
  previous=$word
done

summary= unasked=
if [ -z "$mode" ] && [ -z "$deny" ]; then
  echo "weak-contracts: not asked, which RATTLE_DEV_WEAK_CONTRACTS=on does" >&2
elif [ "$mode" != off ]; then
  if [ "$mode" = explain ]; then
    rm -rf "$state/explain"
    mkdir "$state/explain"
    asking+=(--explain-weak-contracts "$state/explain")
  fi
  rm -f "$state/questions"
  status=0
  ask ${{asking[@]+"${{asking[@]}}"}} 2> "$state/questions.log" || status=$?
  if [ -e "$state/questions" ]; then
    cat "$state/questions.log" >&2
    ! grep -qE '^(warned|failed)' "$state/questions" || summary=$(grep '^summary' "$state/questions" | cut -f2)
  else
    # The step stopped before it asked anything, most likely for an error that the trial gives too.
    unasked=yes
  fi
  if [ "$mode" = only ] || {{ [ -n "$deny" ] && [ $status != 0 ]; }}; then
    [ -z "$unasked" ] || cat "$state/questions.log" >&2
    exit $status
  fi
fi

status=0
./{rattle} theorem --threads "$(nproc)" ${{trying[@]+"${{trying[@]}}"}} --untracked --output "$state/theorem" {common} {specs} {proofs} {root} || status=$?
if [ $status = 0 ]; then
  [ -z "$unasked" ] || cat "$state/questions.log" >&2
  # A trial writes nothing, unless it ends before it begins.
  if [ -e "$state/theorem" ]; then
    echo "{name} has no tests to prove."
  else
    echo "{name} passes its trial${{1:+, given $*}}. Only a build checks the rest, and gives a verdict."
  fi
fi
# Said again, so that a long trial doesn't bury it.
[ -z "$summary" ] || echo "$summary"
exit $status
"""

def _quoted(words):
    return " ".join(["'%s'" % word.replace("'", "'\\''") for word in words])

def _each(option, files):
    return [word for file in files for word in [option, file.short_path]]

def _antt_files(ctx, option, folder, files):
    pairs = ["%s=%s" % (antt_name(ctx, folder, file), file.short_path) for file in files]
    return _quoted([word for pair in pairs for word in [option, pair]])

def dev_script(ctx, interfaces, codegen_interfaces):
    """Returns the DefaultInfo of a script that checks the crate's contracts and its theorem, in one step."""
    contracts = contracts_below(ctx)
    records = depset(transitive = [dep[ProofInfo].all_records for dep in ctx.attr.deps]).to_list()
    logic = logic_for(ctx, "theorem")

    # What both steps take.
    shared = axiom_words(ctx)
    shared += _each("--logic-hashes", [logic.hashes]) + _each("--checked-logic", [logic.checked])
    for name, root in logic.roots.items():
        shared += ["--logic", "%s=%s" % (name, root.short_path.rpartition("/")[0])]
    shared += _each("--interface", interfaces) + _each("--codegen-interface", codegen_interfaces)
    shared += _each("--contracts", contracts.keys())
    common = ["--trial"] + crate_words(ctx) + limits_for(ctx, "theorem") + shared + _each("--records", records)
    asked = questions_words(ctx) + limits_for(ctx, "questions") + shared

    script = ctx.actions.declare_file(ctx.label.name)
    text = _SCRIPT.format(
        asked = _quoted(asked) + " " + _antt_files(ctx, "--antt", "specs", read_by_contracts(ctx)),
        common = _quoted(common),
        hashes = _quoted([logic.hashes.short_path]),
        name = crate_name(ctx),
        proofs = _quoted(selection(ctx)) + " " + _antt_files(ctx, "--antt", "proofs", ctx.files.proofs),
        rattle = ctx.executable._rattle.short_path,
        root = _quoted([ctx.file.root.short_path]),
        specs = _antt_files(ctx, "--spec", "specs", read_by_contracts(ctx)),
    )
    ctx.actions.write(script, text, is_executable = True)

    files = [ctx.executable._rattle, logic.checked, ctx.file.root, logic.hashes]
    files += ctx.files.srcs + ctx.files.specs + ctx.files.proofs
    files += interfaces + codegen_interfaces + contracts.keys() + contracts.values() + records
    return DefaultInfo(executable = script, runfiles = ctx.runfiles(files, transitive_files = logic.sources))
