#!/bin/bash
# Added by d-rattle. Plants errors in the casts between integers and floats (backend/src/Bodies.antt): in
# signedness, rounding, saturation, NaNs and widths. Checks that the proof (backend/src/Proof/Casts.antt)
# refuses each while Bodies.antt itself still checks, and puts the file back.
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
  out=$(LIMIT=110 ./check.sh backend src/Proof/Casts.antt 2>&1)
  code=$?
  first=$(echo "$out" | grep -v DependsOnUnadmitted | grep -m1 "src/[A-Za-z/]*.antt:[0-9]*:[0-9]*: [A-Z][A-Za-z]*:" | cut -c1-200)
  if [ $code = 0 ] || [ -z "$first" ]; then echo "$name: NOT REFUSED (exit $code)"; bad=1; else echo "$name: refused, exit $code :: $first"; fi
}
# Signedness
run sign_swapped "sign_of ty = cond (V.is_signed ty) W.signed W.unsigned" "sign_of ty = cond (V.is_signed ty) W.unsigned W.signed"
run u64_as_signed "float_to_int f IntTy.u64 = some (one (W.change (W.truncate_saturating W.i64 f W.unsigned)))" "float_to_int f IntTy.u64 = some (one (W.change (W.truncate_saturating W.i64 f W.signed)))"
run i32_zero_extended "to_int32 f sign = W.change (W.truncate_saturating W.i32 f sign) ⨾ W.change (W.extend_i32 sign) ⨾ done" "to_int32 f sign = W.change (W.truncate_saturating W.i32 f sign) ⨾ W.change (W.extend_i32 W.unsigned) ⨾ done"
run i8_not_extended "whole_code IntTy.i8 = some (one (W.change (W.extend_low W.i64 W.bits8)))" "whole_code IntTy.i8 = some (low_part Bits8)"
# Rounding: twice, by way of an f64; and to the nearest where MIR drops the fraction
run rounded_twice "int_to_float ty f = bind (whole_code ty) λ code. some (code then one (W.change (W.convert f W.i64 (sign_of ty))))" "int_to_float ty f = bind (whole_code ty) λ code. some (code then W.change (W.convert W.f64 W.i64 (sign_of ty)) ⨾ float_change W.f64 f)"
run rounded_to_nearest "float_to_int f IntTy.i64 = some (one (W.change (W.truncate_saturating W.i64 f W.signed)))" "float_to_int f IntTy.i64 = some (W.float_unary f W.nearest ⨾ W.change (W.truncate_saturating W.i64 f W.signed) ⨾ done)"
# Saturation, and a NaN
run traps_out_of_range "float_to_int f IntTy.i64 = some (one (W.change (W.truncate_saturating W.i64 f W.signed)))" "float_to_int f IntTy.i64 = some (one (W.change (W.truncate W.i64 f W.signed)))"
run u8_not_stopped "float_to_int f IntTy.u8 = some (at_most f (most_u8 f) then to_int32 f W.unsigned)" "float_to_int f IntTy.u8 = some (to_int32 f W.unsigned)"
run i8_not_stopped_below "float_to_int f IntTy.i8 = some (at_most f (most_i8 f) then (at_least f (least_i8 f) then to_int32 f W.signed))" "float_to_int f IntTy.i8 = some (at_most f (most_i8 f) then to_int32 f W.signed)"
run i16_wrong_end "most_i16 W.f32 = 0x46fffe00" "most_i16 W.f32 = 0x47000000"
# Widths
run u16_high_bits_kept "whole_code IntTy.u16 = some (low_part Bits16)" "whole_code IntTy.u16 = some done"
run u64_through_32 "float_to_int f IntTy.u64 = some (one (W.change (W.truncate_saturating W.i64 f W.unsigned)))" "float_to_int f IntTy.u64 = some (to_int32 f W.unsigned)"
cp $T/Bodies.orig $F
cmp $T/Bodies.orig $F && echo restored
git status --short $F
exit $bad
