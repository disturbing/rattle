#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# check.sh SCRIPT SOURCE: the cache that a crate's .dev target keeps must not hide an edit. Asked to, the
# target also warns of a contract that says nothing, from the contracts alone, before the trial.
set -eu
script=$1 source=$2
export RATTLE_DEV_STATE=$TEST_TMPDIR/state

# The script reads its source from the runfiles, so edit a copy of those.
cp -r "$TEST_SRCDIR" "$TEST_TMPDIR/runfiles"
cd "$TEST_TMPDIR/runfiles/$TEST_WORKSPACE"
original=$(cat "$source")

run_with() {
  rm -f "$source"
  sed "$1" <<< "$original" > "$source"
  "./$script" $options > "$TEST_TMPDIR/log" 2>&1
}

# warns yes|no NAME: whether the last run warned.
warns() {
  local found=no
  ! grep -q '^warning\[weak-contract\]' "$TEST_TMPDIR/log" || found=yes
  if [ "$found" != "$1" ]; then
    cat "$TEST_TMPDIR/log"
    echo "warned: $found, when: $2"
    exit 1
  fi
}

# said LINE: the last run printed this line.
said() {
  if ! grep -qxF -- "$1" "$TEST_TMPDIR/log"; then
    cat "$TEST_TMPDIR/log"
    echo "expected: $1"
    exit 1
  fi
}

# summary QUESTIONS FUNCTIONS WARNED NOT_PROVED [SKIPPED]: the line of a run of which nothing failed.
summary() {
  echo "weak-contracts: $1 on $2: $3 warned, $4 not proved, 0 at a limit, 0 failed, ${5:-0 functions} skipped"
}

# asked ...: how much the last run asked.
asked() {
  said "$(summary "$@")"
}

# last LINE: the last run's last line.
last() {
  if [ "$(tail -n 1 "$TEST_TMPDIR/log")" != "$1" ]; then
    cat "$TEST_TMPDIR/log"
    echo "expected as the last line: $1"
    exit 1
  fi
}

# trial yes|no: whether the last run's trial passed.
trial() {
  local found=no
  ! grep -q 'passes its trial' "$TEST_TMPDIR/log" || found=yes
  if [ "$found" != "$1" ]; then
    cat "$TEST_TMPDIR/log"
    echo "a trial passed: $found"
    exit 1
  fi
}
options=

passes() {
  run_with "$2" || { cat "$TEST_TMPDIR/log"; echo "refused: $1"; exit 1; }
}

fails() {
  if run_with "$2" || ! grep -q "$3" "$TEST_TMPDIR/log"; then
    cat "$TEST_TMPDIR/log"
    echo "not refused for $3: $1"
    exit 1
  fi
}

mkdir -p "$RATTLE_DEV_STATE"
echo 'an earlier theorem' > "$RATTLE_DEV_STATE/theorem"
export RATTLE_DEV_WEAK_CONTRACTS=on
passes 'the source as it is' ''
trial yes
asked '4 questions' '2 functions' 0 4
test -n "$(ls "$RATTLE_DEV_STATE/theorem.cache")"
test -n "$(ls "$RATTLE_DEV_STATE/questions.cache")"
fails 'a body that breaks its contract' 's/^    1$/    2/' '`one` has goals'
asked '4 questions' '2 functions' 0 4
passes 'that edit undone' ''
fails "a contract that breaks its caller's proof" '5s/≡ 1/≡ 2/; s/^    1$/    2/' '`same` has goals'
passes 'a new function' '$a pub fn added() {}'
warns no 'no contract is weak'

loose='$a pub fn loose(x: u8) -> u8 ensures { result ≤ 255 } { x }'
warning='warning[weak-contract]: `loose`: this `ensures` holds of any result, so it says nothing about what the function returns'
passes 'a weak contract' "$loose"
warns yes 'a contract is weak'
said "$warning"
asked '6 questions' '3 functions' 1 5
trial yes
last "$(summary '6 questions' '3 functions' 1 5)"
passes 'the same again, over the cache' "$loose"
warns yes 'a contract is weak, and antt has its answers cached'
asked '6 questions' '3 functions' 1 5

# The questions read contracts alone, so a body that isn't proved yet gets its warning all the same.
wrong='$a pub fn wrong(x: u8) -> u8 ensures { result ≤ 255 } ensures { result ≡ x } { 0 }'
fails 'a weak clause beside a body that breaks another' "$wrong" '`wrong` has goals'
warns yes 'the body is not proved'
# Five questions of `wrong`: any result for each clause, no result for the two together, and `result ≡ x` where
# `x` is largest and where it is zero.
last "$(summary '9 questions' '3 functions' 1 8)"

options='--only one'
passes 'another function chosen' "$loose"
warns no 'the weak function is not chosen'
asked '2 questions' '1 function' 0 2
options='--only loose'
passes 'the weak function chosen' "$loose"
warns yes 'the weak function is chosen'
asked '2 questions' '1 function' 1 1
options='--only nothing_here'
# The questions and the trial both refuse it, and it is said once.
fails 'a choice of no function' "$loose" "no function's name starts with \`nothing_here\`"
trial no
if [ "$(grep -c "no function's name starts with" "$TEST_TMPDIR/log")" != 1 ]; then
  cat "$TEST_TMPDIR/log"
  echo 'the error is said more than once'
  exit 1
fi
# A closure's clause is in a body, which the questions don't read, so it is neither asked about nor counted.
closure='$a pub fn applies() -> u8 { let same = |x: u8| -> u8 ensures { result ≤ 255 } { x }; same(1) }'
options=
passes 'a closure with a contract' "$closure"
warns no 'only a closure is added'
asked '4 questions' '2 functions' 0 4

options=--deny-weak-contracts
fails 'a denied warning' "$loose" 'a contract is weak or a question failed'
warns yes 'it is denied'
trial no
options='--only one --deny-weak-contracts'
passes 'nothing to deny' "$loose"
trial yes

# Unasked, it runs no question, so an edit waits only for its trial. It says so, since silence would look like a
# contract that is fine. To deny weak contracts is to ask.
unset RATTLE_DEV_WEAK_CONTRACTS
rm -f "$RATTLE_DEV_STATE/questions" "$RATTLE_DEV_STATE/questions.log"
options=
passes 'nothing asked' "$loose"
warns no 'nothing is asked'
said 'weak-contracts: not asked, which RATTLE_DEV_WEAK_CONTRACTS=on does'
trial yes
if [ -e "$RATTLE_DEV_STATE/questions" ] || [ -e "$RATTLE_DEV_STATE/questions.log" ]; then
  echo 'the questions ran, and nothing asked for them'
  exit 1
fi
options=--deny-weak-contracts
fails 'a denied warning, with no setting' "$loose" 'a contract is weak or a question failed'
warns yes 'it is denied, with no setting'
trial no

export RATTLE_DEV_WEAK_CONTRACTS=explain
options='--only loose'
# Twice, since the second run has the first run's files to clear away.
for run in first second; do
  passes "the questions explained, the $run time" "$loose"
  asked '2 questions' '1 function' 1 1
  lines=$(grep -c '^weak-contracts: explain: ' "$TEST_TMPDIR/log" || true)
  files=$(find "$RATTLE_DEV_STATE/explain" -name '*.antt' | wc -l | tr -d ' ')
  if [ "$lines $files" != '2 2' ]; then
    cat "$TEST_TMPDIR/log"
    echo "explained $lines lines and $files files, not 2 and 2, the $run time"
    exit 1
  fi
done

# Only the questions, which a body that isn't proved doesn't stop.
export RATTLE_DEV_WEAK_CONTRACTS=only
options=
passes 'only the questions' "$wrong"
warns yes 'only the questions'
trial no

export RATTLE_DEV_WEAK_CONTRACTS=off
passes 'warnings turned off' "$loose"
warns no 'warnings are off'
if grep -q '^weak-contracts:' "$TEST_TMPDIR/log"; then
  cat "$TEST_TMPDIR/log"
  echo 'warnings are off, and something still says it'
  exit 1
fi
export RATTLE_DEV_WEAK_CONTRACTS=nonsense
fails 'a mode that there is not' "$loose" 'is off, on, explain or only, not nonsense'
unset RATTLE_DEV_WEAK_CONTRACTS

# One question's file, asked again. The path may be relative to where `bazel run` was.
export RATTLE_DEV_WEAK_CONTRACTS=explain
options='--only loose'
passes 'the questions explained' "$loose"
unset RATTLE_DEV_WEAK_CONTRACTS
asked_file=$(grep -l ': warned$' "$RATTLE_DEV_STATE"/explain/*.antt)
cp "$asked_file" "$TEST_TMPDIR/question.antt"
export RATTLE_DEV_ASK=question.antt BUILD_WORKING_DIRECTORY=$TEST_TMPDIR
options=
passes 'one question asked again' "$loose"
said "weak-contracts: $TEST_TMPDIR/question.antt: antt accepts it, so what it claims holds"
trial no
