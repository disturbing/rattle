#!/bin/bash
# Added by d-rattle. Plants errors in when a store leaves out its mask (`fits_in` and `store_fitting` in
# backend/src/Words.antt). Checks that the proof (backend/src/Proof/Promoting.antt) refuses each while Words.antt itself
# still checks, and puts the file back.
R=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d)
cd "$R"
F=backend/src/Words.antt
cp $F $T/Words.orig
bad=0
run() {
  name="$1"; shift
  cp $T/Words.orig $F
  python3 "$R/tools/plant.py" $F "$1" "$2" || { echo "$name: PLANT FAILED"; bad=1; return; }
  LIMIT=110 ./check.sh backend src/Words.antt > $T/code.out 2>&1 || { echo "$name: PLANT DOES NOT COMPILE"; bad=1; return; }
  out=$(LIMIT=600 ./check.sh backend src/Proof/Promoting.antt 2>&1)
  code=$?
  first=$(echo "$out" | grep -v DependsOnUnadmitted | grep -m1 "src/[A-Za-z/]*.antt:[0-9]*:[0-9]*: [A-Z][A-Za-z]*:" | cut -c1-200)
  if [ $code = 0 ] || [ -z "$first" ]; then echo "$name: NOT REFUSED (exit $code)"; bad=1; else echo "$name: refused, exit $code :: $first"; fi
}
# Control: the unplanted files pass, so a refusal below is the plant's.
if LIMIT=600 ./check.sh backend src/Proof/Promoting.antt > $T/control.out 2>&1; then echo "control: passes"; else echo "control: FAILS"; bad=1; fi
run wider_load "fits_in w (load v _) = leb (byte_count v) (byte_count w)" "fits_in w (load v _) = leb (byte_count w) (byte_count v)"
run any_load "fits_in w (load v _) = leb (byte_count v) (byte_count w)" "fits_in w (load v _) = true"
run number_too_large "fits_in w (number n) = ltb (n % 2 ^ 64) (2 ^ bit_count w)" "fits_in w (number n) = leb (n % 2 ^ 64) (2 ^ bit_count w)"
run wider_extension "fits_in w (unary (zero_extend v) _) = leb (byte_count v) (byte_count w)" "fits_in w (unary (zero_extend v) _) = true"
run or_of_one "fits_in w (binary or a b) = fits_in w a && fits_in w b" "fits_in w (binary or a b) = fits_in w a || fits_in w b"
run xor_of_one "fits_in w (binary xor a b) = fits_in w a && fits_in w b" "fits_in w (binary xor a b) = fits_in w a || fits_in w b"
run choice_of_one "fits_in w (choose _ a b) = fits_in w a && fits_in w b" "fits_in w (choose _ a b) = fits_in w a"
run sums_fit "fits_in _ (binary is_equal _ _) = true" "fits_in _ (binary add _ _) = true"
run never_masked "    cond fits (value >> some" "    cond true (value >> some"
cp $T/Words.orig $F
cmp $T/Words.orig $F && echo restored
git status --short $F
exit $bad
