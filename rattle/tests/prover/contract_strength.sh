#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# The `questions` step warns of an `ensures` that holds of any result, of one that no result can meet at any or at
# some arguments, and of a `requires` that no arguments meet, only where antt proves it. It asks the contracts
# alone, so it needs no proof, and it writes a report and nothing that another step reads.
source "$(dirname "$0")/steps.sh"
# The second crate declares a `Model`, which only the library may.
library=lib,more

# Each function is on the line that its warning names.
cat > "$work/lib.rt" << 'END'
#[lang = "prelude"] pub mod prelude {}
pub fn any_result(x: u8, y: u8) -> u8 ensures any { result ≤ result + x } { y }
fn below_256(a: u8) -> u8 ensures { result < 256 } { a }
pub fn at_most_200(a: u8) -> u8 ensures { result ≤ 200 } { a / 2 }
pub fn at_least(x: u8) -> u8 ensures { x ≤ result } { x }
pub fn never(x: u8) -> u8 requires low { x ≤ 2 } requires high { 5 ≤ x } ensures { result ≡ 7 } { 0 }
pub fn between(x: u8) -> u8 requires low { x ≤ 5 } requires high { 2 ≤ x } ensures { result ≡ x } { x }
fn shifted(x: u8, y: u8) -> u8 requires { x ≤ y } ensures { x ≤ y + result } { 0 }
pub fn squared(x: u8) -> u8 ensures { result < result * result + 1 + x } { x }
pub fn calls() -> u8 { let _ = below_256(1); shifted(1, 2) }
pub fn both_ranges(x: u8, y: u8) -> u8 ensures { x + y < 511 } { x }
pub fn range_and_requires(x: u8, y: u8) -> u8 requires { y ≤ 9 } ensures { x + y < 265 } { x }
pub fn over(x: u8) -> u8 ensures { result ≡ 300 } { loop {} }
pub fn clash(x: u8) -> u8 ensures low { result ≤ 2 } ensures high { 5 ≤ result } { loop {} }
fn hidden_over(x: u8) -> u8 ensures { result ≡ 300 } { loop {} }
pub fn past_argument(x: u8) -> u8 ensures { result + 256 ≤ x } { loop {} }
pub fn under_requires(x: u8) -> u8 requires { x < 3 } ensures { result + 3 ≤ x } { loop {} }
pub fn no_argument(x: u8) -> u8 requires { 256 ≤ x } ensures { result ≡ 0 } { 0 }
pub fn ordered(x: u8) -> u8 ensures low { 2 ≤ result } ensures high { result ≤ 5 } { 3 }
pub fn successor(x: u8) -> u8 ensures { result ≡ x + 1 } { loop {} }
fn hidden_sum(x: u8, y: u8) -> u8 ensures { result ≡ x + y } { loop {} }
pub fn from_zero(x: u8) -> u8 ensures { result ≡ 256 - x } { loop {} }
pub fn some_successor(x: u8) -> u8 requires { 200 ≤ x } ensures { result ≡ x + 1 } { loop {} }
pub fn bounded(x: u8) -> u8 requires { x ≤ 9 } ensures { result ≡ x + 200 } { loop {} }
pub fn may_panic(x: u8) -> u8 ensures { result ≡ x + 1 } panics_only_if { x ≡ 255 } { loop {} }
pub fn spec_clash(x: u8) -> u8 ensures low { result ≡ x } ensures high { result ≡ specs.limit x } { loop {} }
pub fn spec_any(x: u8) -> u8 ensures { result < specs.limit 255 } { loop {} }
pub fn spec_never(x: u8) -> u8 requires { specs.limit x ≤ x } ensures { result ≡ 0 } { loop {} }
pub fn spec_successor(x: u8) -> u8 ensures { result ≡ specs.limit x } { loop {} }
pub fn both_specs() -> u8 ensures { result ≡ specs.same (specs.limit 299) } { loop {} }
pub fn spec_sound() -> u8 ensures { result ≡ specs.limit 3 } { loop {} }
pub fn spec_sealed(x: u8) -> u8 ensures { result < specs.sealed x } { loop {} }
pub trait Counted { fn count(x: u8) -> u8 ensures { result ≤ x }; }
pub struct One;
impl Counted for One { fn count(x: u8) -> u8 { x } }
pub fn counted<T: Counted>(x: u8) -> u8 ensures { result ≤ x } { T::count(x) }
pub fn sized(x: usize) -> usize ensures { result ≡ x + 1 } { loop {} }
END

cat > "$work/specs.antt" << 'END'
from Prim.Native.Nat use ℕ, ◌+◌

-- A tactic sees inside this one only with an `unfolding` line.
unfoldable pub limit : ℕ → ℕ
limit x = x + 1

abbrev pub same : ℕ → ℕ
same x = x

-- No line opens this one.
pub sealed : ℕ → ℕ
sealed x = 0
END

# The second crate: what a question has to read beside a plain function of numbers.
cat > "$work/more.rt" << 'END'
#[lang = "prelude"] pub mod prelude {} #[lang = "model"] pub trait Model {}
ghost { from Rattle.more.specs use same, Small };
pub struct Counter { count: u8 }
impl Model for Counter { ghost Value = { ℕ }; ghost Counter = { λ count. count }; }
impl Counter {
    pub fn below(&self) -> u8 ensures { result < 256 } { self.count }
    pub fn past(&self) -> u8 ensures { result ≡ self.now + 256 } { loop {} }
    pub fn kept(&self) -> u8 ensures { result ≡ self.now } { self.count }
}
pub fn pick<T>(x: &T, y: u8) -> u8 ensures { result < 256 } { y }
pub fn imported(x: u8) -> u8 ensures { result < same 256 } { x }
pub fn ghosted(x: u8) -> u8 ghost bound: { Small } ensures { result < 256 } { x }
pub fn module_spec(x: u8) -> u8 ensures { result < specs.bounds.top 255 } { x }
pub fn passed_on(x: u8) -> u8 ensures { result < specs.roof 255 } { x }
pub fn stops(x: u8) -> ! requires { 256 ≤ x } ensures { ⊥ } { loop {} }
END

# Pigeons that don't fit: no values meet the `requires`, which antt finds of seven and gives up on of nine.
pigeons() {
  local count=$1 i j parameters=() clauses=""
  for ((i = 0; i < count; i++)); do
    parameters+=("x$i: u8")
    clauses+=" requires b$i { x$i < $((count - 1)) }"
    for ((j = 0; j < i; j++)); do
      clauses+=" requires d${j}_$i { ¬ (x$j ≡ x$i) }"
    done
  done
  local list
  list=$(printf '%s, ' "${parameters[@]}")
  echo "pub fn pigeons_$count(${list%, }) -> u8$clauses ensures { result ≡ 0 } { 0 }"
}
pigeons 7 >> "$work/more.rt"
pigeons 9 >> "$work/more.rt"
# Words that antt reserves, as names of parameters.
echo 'pub fn reserved(open: u8, data: u8) -> u8 ensures { result ≤ 255 } ensures { result ≡ 1 } { 1 }' >> "$work/more.rt"

cat > "$work/more.antt" << 'END'
pub mod Bounds

from Prim.Native.Nat use ℕ
pub use Rattle.more.specs.Bounds as bounds
pub from Rattle.more.specs.Bounds use roof

abbrev pub same : ℕ → ℕ
same x = x

abbrev pub Small : Type 0
Small = ℕ
END

cat > "$work/Bounds.antt" << 'END'
from Prim.Native.Nat use ℕ, ◌+◌

unfoldable pub top : ℕ → ℕ
top x = x + 1

unfoldable pub roof : ℕ → ℕ
roof x = x + 1
END

# The crate's arguments of the `contracts` step, which `questions` takes too.
of_lib=(lib "${logic[@]}" --checked-logic "$work/lib.logic" "$work/lib.rt" --antt "Lib.antt=$work/specs.antt")
of_more=(more "${logic[@]}" --checked-logic "$work/lib.logic" "$work/more.rt" --antt "Lib.antt=$work/more.antt"
  --antt "Bounds.antt=$work/Bounds.antt")
step logic lib "${logic[@]}"

# A `questions` run writes its report and nothing that another step reads.
step contracts "${of_lib[@]}"
mkdir -p "$work/before"
for file in "$work"/lib.contracts*; do
  if [ -f "$file" ]; then
    cp "$file" "$work/before"
  fi
done
step questions "${of_lib[@]}" 2> "$work/warnings"
cp "$work/lib.questions" "$work/report"
if ls -d "$work"/lib.questions.* 2> /dev/null | grep -v '\.cache$'; then
  echo "a questions run wrote files beside its report"
  exit 1
fi
step contracts "${of_lib[@]}"
for file in "$work"/before/*; do
  if ! cmp -s "$file" "$work/$(basename "$file")"; then
    echo "the contracts changed: $(basename "$file")"
    exit 1
  fi
done

# told LINE FUNCTION MESSAGE: the warning at that line of the crate, in the last run's output.
crate=lib
said=warnings
told() {
  if ! grep -B1 -F "$crate.rt:$1:" "$work/$said" | grep -qF -- "warning[weak-contract]: \`$2\`: $3"; then
    echo "expected at line $1, of $2: $3"
    cat "$work/$said"
    exit 1
  fi
}

# warnings COUNT: how many the last run gave.
warnings() {
  local count
  count=$(grep -c '^warning\[weak-contract\]' "$work/$said" || true)
  if [ "$count" != "$1" ]; then
    echo "expected $1 warnings, not $count:"
    cat "$work/$said"
    exit 1
  fi
}

# counts FILE COUNTS: the line that says how much was asked.
counts() {
  if ! grep -qxF -- "weak-contracts: $2" "$1"; then
    echo "expected: weak-contracts: $2"
    cat "$1"
    exit 1
  fi
}

# reports FILE LINE: the report has this line, with `|` for a tab.
reports() {
  if ! tr '\t' '|' < "$1" | grep -qF -- "$2"; then
    echo "expected in the report: $2"
    cat "$1"
    exit 1
  fi
}

told 2 any_result '`any` holds of any result, so it says nothing about what the function returns'
told 3 below_256 'this `ensures` holds of any result'
told 6 never 'no arguments meet this `requires`, so each `ensures` of the function holds of any result'
told 8 shifted 'this `ensures` holds of any result'

# These need the range of both arguments, and of one with what `requires` says.
told 11 both_ranges 'this `ensures` holds of any result'
told 12 range_and_requires 'this `ensures` holds of any result'

# These need the range of the result, of an argument, or what `requires` says. A private function too.
told 13 over 'no result can meet this `ensures`'
told 14 clash "no result can meet this \`ensures\` together with the function's other \`ensures\` clauses"
told 15 hidden_over 'no result can meet this `ensures`'
told 16 past_argument 'no result can meet this `ensures`'
told 17 under_requires 'no result can meet this `ensures`'
told 18 no_argument 'no arguments meet this `requires`'

# A `result ≡ E` clause whose `E` has no value of the result's type at the largest or the least arguments.
told 20 successor 'no result meets this `ensures` where `x` = 255'
told 21 hidden_sum 'no result meets this `ensures` where `x` = 255 and `y` = 255'
told 22 from_zero 'no result meets this `ensures` where `x` = 0'
told 23 some_successor 'no result meets this `ensures` where `x` = 255'

# What only the definition of an `unfoldable` spec shows.
told 26 spec_clash "no result can meet this \`ensures\` together with the function's other \`ensures\` clauses"
told 27 spec_any 'this `ensures` holds of any result'
told 28 spec_never 'no arguments meet this `requires`'
told 29 spec_successor 'no result meets this `ensures` where `x` = 255'
told 30 both_specs 'no result can meet this `ensures`'

# A good clause, one under a `requires` that is never met, and one that grind_qf can't settle get none. Nor does
# one whose `E` fits under its `requires`, one of a function that says when it panics, or one that names a spec
# that no line opens.
warnings 21

# No question fails. Three functions have something that isn't asked: a trait's method, a function that says when
# it panics, and one whose `usize` result has no largest value here.
asked='80 questions on 32 functions: 21 warned, 59 not proved, 0 at a limit, 0 failed, 3 functions skipped'
counts "$work/warnings" "$asked"

# The report has each warning with its key, and what wasn't asked.
reports "$work/report" 'weak-contracts report 1'
reports "$work/report" 'warned|any_result: any result: any|'
reports "$work/report" 'warned|never: never met|'
reports "$work/report" 'warned|clash: no result|'
reports "$work/report" 'warned|from_zero: no result at zero|'
reports "$work/report" 'skipped|sized|'
reports "$work/report" "summary|weak-contracts: $asked"
if [ "$(grep -c '^warned' "$work/report")" != 21 ] || grep -q '^failed' "$work/report"; then
  echo "the report:"
  cat "$work/report"
  exit 1
fi
if ! (tail -n +2 "$work/report" | LC_ALL=C sort -c); then
  echo "the report's lines aren't sorted"
  exit 1
fi

# The report doesn't depend on how many questions one check takes, or on whether proofs are confirmed together.
for how in '--questions-per-batch 1' '--questions-per-batch 7' '--questions-one-by-one'; do
  # shellcheck disable=SC2086
  step questions "${of_lib[@]}" $how 2> "$work/again"
  if ! cmp "$work/report" "$work/lib.questions"; then
    echo "$how changed the report"
    diff "$work/report" "$work/lib.questions" || true
    exit 1
  fi
done

# refused MESSAGE COMMAND...
refused() {
  if ! fails "${@:2}" || ! grep -qF -- "$1" "$work/errors"; then
    echo "expected the refusal: $1"
    cat "$work/errors"
    exit 1
  fi
}

refused 'only the `questions` step takes `--ask`' step contracts "${of_lib[@]}" --ask "$work/specs.antt"

# only PREFIX LINE...: asking about the functions so named warns at these lines, and no others.
only() {
  step questions "${of_lib[@]}" --only "$1" 2> "$work/only"
  local found
  found=$(grep -o 'lib\.rt:[0-9]*' "$work/only" | cut -d: -f2 | sort -n | tr '\n' ' ' || true)
  if [ "${found% }" != "${*:2}" ]; then
    echo "--only $1 warned at the lines: $found"
    cat "$work/only"
    exit 1
  fi
}

only clash 14
counts "$work/only" '3 questions on 1 function: 1 warned, 2 not proved, 0 at a limit, 0 failed, 0 functions skipped'
only hidden_ 15 21
counts "$work/only" '5 questions on 2 functions: 2 warned, 3 not proved, 0 at a limit, 0 failed, 0 functions skipped'
only spec_ 26 27 28 29
counts "$work/only" '13 questions on 6 functions: 4 warned, 9 not proved, 0 at a limit, 0 failed, 0 functions skipped'
only at_most_200
counts "$work/only" '2 questions on 1 function: 0 warned, 2 not proved, 0 at a limit, 0 failed, 0 functions skipped'

# A name that no function starts with would otherwise look like finding nothing.
refused 'nothing_here' step questions "${of_lib[@]}" --only nothing_here

# A denied warning fails the step, which has written its report by then.
rm -f "$work/lib.questions"
refused 'a contract is weak or a question failed' step questions "${of_lib[@]}" --deny-weak-contracts
cmp "$work/report" "$work/lib.questions"
step questions "${of_lib[@]}" --only at_most_200 --deny-weak-contracts 2> "$work/only"

# A question that antt can't read is counted as failed, and is denied.
refused 'a contract is weak or a question failed' \
  step questions "${of_lib[@]}" --only at_most_200 --questions-tactic no_such_tactic --deny-weak-contracts
counts "$work/errors" '2 questions on 1 function: 0 warned, 0 not proved, 0 at a limit, 2 failed, 0 functions skipped'
reports "$work/lib.questions" 'failed|at_most_200: any result|'

# What the second crate has: a private field with `impl Model`, `&self`, a generic, names from a `ghost` import, a
# spec of a module and one that is passed on, a function that returns `!`, and a question that antt gives up on.
crate=more
said=more.said
step questions "${of_more[@]}" 2> "$work/more.said"
told 6 'impl-Counter-below' 'this `ensures` holds of any result'
told 7 'impl-Counter-past' 'no result can meet this `ensures`'
told 10 pick 'this `ensures` holds of any result'
told 11 imported 'this `ensures` holds of any result'
told 12 ghosted 'this `ensures` holds of any result'
told 13 module_spec 'this `ensures` holds of any result'
told 14 passed_on 'this `ensures` holds of any result'
told 15 stops 'no arguments meet this `requires`'
told 16 pigeons_7 'no arguments meet this `requires`'
told 18 reserved 'this `ensures` holds of any result'
warnings 10
reports "$work/more.questions" 'at-a-limit|pigeons_9: never met|'
reports "$work/more.questions" 'skipped|stops|'
if grep -q '^failed' "$work/more.questions"; then
  echo "a question of the second crate failed:"
  cat "$work/more.said"
  exit 1
fi
cp "$work/more.questions" "$work/more.report"

# explain CRATE OPTION...: writes the questions of the crate's functions so named into $work/explain.
explain() {
  local -n given="of_$1"
  rm -rf "$work/explain"
  mkdir "$work/explain"
  step questions "${given[@]}" --explain-weak-contracts "$work/explain" "${@:2}" 2> "$work/explained"
}

# Explaining changes no report, and every term of every question is one that the file can say.
explain lib
cmp "$work/report" "$work/lib.questions"
counts "$work/explained" "$asked"
if grep -l '?unprinted' "$work"/explain/*.antt; then
  echo "a question has a term that isn't printed"
  exit 1
fi
explain more
cmp "$work/more.report" "$work/more.questions"
if grep -l '?unprinted' "$work"/explain/*.antt; then
  echo "a question has a term that isn't printed"
  exit 1
fi

# asks CRATE FILE VERDICT: what `--ask` says of a question's file.
asks() {
  local -n given="of_$1"
  step questions "${given[@]}" --ask "$2" 2> "$work/answer"
  if ! grep -qxF -- "weak-contracts: $2: antt $3" "$work/answer"; then
    echo "expected antt $3: $2"
    cat "$2" "$work/answer"
    exit 1
  fi
}

# the FUNCTION SAID: the file of the one question of that function's that had this outcome.
the() {
  local found
  found=$(grep -lE "^-- $1: .*: $2\$" "$work"/explain/*.antt)
  if [ "$(echo "$found" | wc -l)" != 1 ]; then
    echo "not one file of $1 $2: $found" >&2
    exit 1
  fi
  echo "$found"
}
# Each question's file gets from antt what the question got.
for crate in lib more; do
  explain $crate
  for file in "$work"/explain/*.antt; do
    if head -1 "$file" | grep -qE ': warned(, and another warning says what it would)?$'; then
      asks $crate "$file" 'accepts it, so what it claims holds'
    else
      asks $crate "$file" 'refuses it'
    fi
  done
done

# An edited question is asked again: without its hole antt says what is left to prove.
explain lib --only clash
file=$(the clash warned)
sed 's/grind_qf$/?/' "$file" > "$work/edited.antt"
step questions "${of_lib[@]}" --ask "$work/edited.antt" 2> "$work/answer"
if ! grep -qF 'this hole needs' "$work/answer"; then
  cat "$work/edited.antt" "$work/answer"
  exit 1
fi

# A crate between passes a type on, so the one above asks of it without having its crate as a dependency.
library=lib
echo 'mod point { pub struct Point { pub x: u8 } } pub use point::Point;' > "$work/low.rt"
echo 'pub use low::Point; pub fn x(it: Point) -> u8 { it.x }' > "$work/mid.rt"
echo 'pub fn takes(it: mid::Point) -> u8 ensures { result < 256 } { mid::x(it) }' > "$work/top.rt"
step interface lib "$work/lib.rt"
on_lib=(--interface "$work/lib.interface" --contracts "$work/lib.contracts")
of_low=("${logic[@]}" --checked-logic "$work/lib.logic" "${on_lib[@]}")
step interface low --interface "$work/lib.interface" "$work/low.rt"
step contracts low "${of_low[@]}" "$work/low.rt"
on_low=("$work/mid.rt" --interface "$work/low.interface")
step interface mid --interface "$work/lib.interface" "${on_low[@]}"
step contracts mid "${of_low[@]}" "${on_low[@]}" --contracts "$work/low.contracts"
on_mid=("$work/top.rt" --interface "$work/mid.interface")
step interface top --interface "$work/lib.interface" "${on_mid[@]}"
crate=top
said=top.said
step questions top "${of_low[@]}" "${on_mid[@]}" --contracts "$work/mid.contracts" 2> "$work/top.said"
told 1 takes 'this `ensures` holds of any result'
warnings 1
counts "$work/top.said" '2 questions on 1 function: 1 warned, 1 not proved, 0 at a limit, 0 failed, 0 functions skipped'
