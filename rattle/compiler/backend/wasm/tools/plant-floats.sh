#!/bin/bash
# Added by d-rattle. Plants errors in the square root, the whole numbers, the sign, `copy_sign` and constants
# (backend/src/Bodies.antt): a wrong instruction, a wrong width, a wrong form. Checks that the proof
# (backend/src/Proof/{FloatOps,FloatUnary,ChosenBits}.antt) refuses each while Bodies.antt itself still checks, and
# puts the file back.
R=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d)
cd "$R"
F=backend/src/Bodies.antt
cp $F $T/Bodies.orig
bad=0
run() {
  name="$1"; shift
  cp $T/Bodies.orig $F
  python3 "$R/tools/plant.py" $F "$1" "$2" || { echo "$name: PLANT FAILED"; bad=1; return; }
  LIMIT=110 ./check.sh backend src/Bodies.antt > $T/code.out 2>&1 || { echo "$name: PLANT DOES NOT COMPILE"; bad=1; return; }
  out=$(LIMIT=110 ./check.sh backend src/Proof/Specials.antt 2>&1)
  code=$?
  first=$(echo "$out" | grep -v DependsOnUnadmitted | grep -m1 "src/[A-Za-z/]*.antt:[0-9]*:[0-9]*: [A-Z][A-Za-z]*:" | cut -c1-200)
  if [ $code = 0 ] || [ -z "$first" ]; then echo "$name: NOT REFUSED (exit $code)"; bad=1; else echo "$name: refused, exit $code :: $first"; fi
}
# Control: the unplanted files pass, so a refusal below is the plant's.
if LIMIT=600 ./check.sh backend src/Proof/Specials.antt > $T/control.out 2>&1; then echo "control: passes"; else echo "control: FAILS"; bad=1; fi
# The instruction
run floor_is_ceil "float_whole toward_negative = some W.floor" "float_whole toward_negative = some W.ceil"
run ceil_is_floor "float_whole toward_positive = some W.ceil" "float_whole toward_positive = some W.floor"
run trunc_is_floor "float_whole toward_zero = some W.trunc" "float_whole toward_zero = some W.floor"
run ties_even_is_trunc "float_whole ties_even = some W.nearest" "float_whole ties_even = some W.trunc"
run ties_away_is_nearest "float_whole ties_away = none" "float_whole ties_away = some W.nearest"
# Ties away from zero
run a_whole_half "just_below_half W.f64 = 0x3fdfffffffffffff" "just_below_half W.f64 = 0x3fe0000000000000"
run a_whole_half_f32 "just_below_half W.f32 = 0x3effffff" "just_below_half W.f32 = 0x3f000000"
run half_unsigned "⨾ (operand then W.float_binary f W.copysign ⨾ W.float_binary f W.plus" "⨾ (operand then W.float_binary f W.copysign ⨾ W.float_unary f W.abs ⨾ W.float_binary f W.plus"
run away_to_even "W.float_binary f W.plus ⨾ W.float_unary f W.trunc ⨾ done))" "W.float_binary f W.plus ⨾ W.float_unary f W.nearest ⨾ done))"
run half_taken_off "W.float_binary f W.copysign ⨾ W.float_binary f W.plus" "W.float_binary f W.copysign ⨾ W.float_binary f W.minus"
run sqrt_is_nearest "float_unary_op (sqrt _) = some W.sqrt" "float_unary_op (sqrt _) = some W.nearest"
run copysign_is_minus "float_operation copy_sign f = some (W.float_binary f W.copysign ⨾ from_float f)" "float_operation copy_sign f = some (W.float_binary f W.minus ⨾ from_float f)"
run copysign_kept_is_plus "float_arith copy_sign W.f64 = some W.copysign" "float_arith copy_sign W.f64 = some W.plus"
run neg_is_abs "float_unary_op neg = some W.neg" "float_unary_op neg = some W.abs"
run abs_is_neg "float_unary_op (abs strict) = some W.abs" "float_unary_op (abs strict) = some W.neg"
run abs_in_any_mode "float_unary_op (abs strict) = some W.abs" "float_unary_op (abs _) = some W.neg"
# The width
run one_as_f64 "steps ← float_steps op f (passed_code it then to_float f)" "steps ← float_steps op W.f64 (passed_code it then to_float f)"
run one_in_as_f64 "steps ← float_steps op f it'" "steps ← float_steps op W.f64 it'"
run copysign_as_f64 "float_operation copy_sign f = some (W.float_binary f W.copysign ⨾ from_float f)" "float_operation copy_sign f = some (W.float_binary W.f64 W.copysign ⨾ from_float f)"
# The form that the result is kept in
run word_not_reinterpreted "some (steps then from_float f then keep temporary home)" "some (steps then keep temporary home)"
run kept_as_word "kept ← cast_keep (as_a_float f) home" "kept ← cast_keep as_a_word home"
# `choose_bits` of a constant
run constant_off_by_one "some (number_code bits then keep temporary home)" "some (number_code (bits + 1) then keep temporary home)"
run constant_in_off_by_one "some (number_code bits then kept)" "some (number_code (bits + 1) then kept)"
cp $T/Bodies.orig $F
cmp $T/Bodies.orig $F && echo restored
git status --short $F
exit $bad
