#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# `--weak-contracts` warns of an `ensures` that holds of any result, of one that no result can meet at any or at
# some arguments, and of a `requires` that no arguments meet, only where antt proves it. The theorem is the same
# either way.
source "$(dirname "$0")/steps.sh"
library=lib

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

cat > "$work/Proofs.antt" << 'END'
from RattleGenerated.Prelude use ThisTarget
mod proofs {𝓁} ⦃this_target : ThisTarget⦄ where
pub from native.List use lengths as default_tactic
END

source=(--checked-logic "$work/lib.logic" "$work/lib.rt")
step logic lib "${logic[@]}"
step contracts lib "${logic[@]}" "${source[@]}" --antt "Lib.antt=$work/specs.antt"
theorem=(lib "${logic[@]}" "${source[@]}" --contracts "$work/lib.contracts" --antt "Lib.antt=$work/Proofs.antt")
step theorem "${theorem[@]}" 2> "$work/plain"
cp "$work/lib.theorem" "$work/plain.theorem"
step theorem "${theorem[@]}" --weak-contracts 2> "$work/warnings"

if grep -q warning "$work/plain"; then
  echo "it warned without the flag:"
  cat "$work/plain"
  exit 1
fi
if ! cmp -s "$work/plain.theorem" "$work/lib.theorem"; then
  echo "the flag changed the theorem"
  exit 1
fi

# told LINE MESSAGE: the warning at that line of lib.rt.
told() {
  if ! grep -B1 -F "lib.rt:$1:" "$work/warnings" | grep -qF -- "warning: $2"; then
    echo "expected at line $1: $2"
    cat "$work/warnings"
    exit 1
  fi
}

told 2 '`any` holds of any result, so it says nothing about what the function returns'
told 3 'this `ensures` holds of any result'
told 6 'no arguments meet this `requires`, so each `ensures` of the function holds of any result'
told 8 'this `ensures` holds of any result'

# These need the range of both arguments, and of one with what `requires` says.
told 11 'this `ensures` holds of any result'
told 12 'this `ensures` holds of any result'

# These need the range of the result, of an argument, or what `requires` says. A private function too.
told 13 'no result can meet this `ensures`'
told 14 "no result can meet this \`ensures\` together with the function's other \`ensures\` clauses"
told 15 'no result can meet this `ensures`'
told 16 'no result can meet this `ensures`'
told 17 'no result can meet this `ensures`'
told 18 'no arguments meet this `requires`'

# A `result ≡ E` clause whose `E` has no value of the result's type at the largest or the least arguments.
told 20 'no result meets this `ensures` where `x` = 255'
told 21 'no result meets this `ensures` where `x` = 255 and `y` = 255'
told 22 'no result meets this `ensures` where `x` = 0'
told 23 'no result meets this `ensures` where `x` = 255'

# What only the definition of an `unfoldable` spec shows.
told 26 "no result can meet this \`ensures\` together with the function's other \`ensures\` clauses"
told 27 'this `ensures` holds of any result'
told 28 'no arguments meet this `requires`'
told 29 'no result meets this `ensures` where `x` = 255'
told 30 'no result can meet this `ensures`'

# A good clause, one under a `requires` that is never met, and one that grind_qf can't settle get none. Nor does
# one whose `E` fits under its `requires`, one of a function that says when it panics, or one that names a spec
# that no line opens.
count=$(grep -c '^warning' "$work/warnings" || true)
if [ "$count" != 21 ]; then
  echo "expected 21 warnings, not $count:"
  cat "$work/warnings"
  exit 1
fi

# refused MESSAGE COMMAND...
refused() {
  if ! fails "${@:2}" || ! grep -qF -- "$1" "$work/errors"; then
    echo "expected the refusal: $1"
    cat "$work/errors"
    exit 1
  fi
}

refused 'only the `theorem` step takes `--weak-contracts`' \
  step contracts lib "${logic[@]}" "${source[@]}" --weak-contracts
refused '`--weak-contracts` needs a whole theorem, not `--trial`' step theorem "${theorem[@]}" --weak-contracts --trial
