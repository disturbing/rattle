#!/bin/bash
# Modified by d-rattle: the plants whose text had left the code are brought up to date.
# Plants errors in the code for calls, the callee's prologue and functions (backend/src/Bodies.antt),
# checks that the theorem for functions (backend/src/Proof/Functions.antt, which rests on the proofs
# of calls, direct calls and the prologue) refuses each, and puts the file back.
# Run it through `heavy low 8`; ONLY="NAME …" runs only those.
R=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d)
cd "$R"
F=backend/src/Bodies.antt
cp $F $T/Bodies.orig
run() {
  name="$1"; shift
  [ -z "${ONLY:-}" ] || [[ " $ONLY " == *" $name "* ]] || return
  cp $T/Bodies.orig $F
  python3 "$R/tools/plant.py" $F "$1" "$2" || { echo "$name: PLANT FAILED"; return; }
  out=$(LIMIT=110 ./check.sh backend src/Proof/Functions.antt 2>&1)
  code=$?
  first=$(echo "$out" | grep -m1 "error\|Mismatch\|rejected\|Refused\|: [A-Z][A-Za-z]*:" | cut -c1-200)
  echo "$name: exit $code :: $first"
}
run unchanged "first_own = 9" "first_own = 9"
run direct_wrong_place "some (one (W.call (first_own + index)))" "some (one (W.call (first_own + index + 1)))"
run result_address_off "(W.local_get frame_pointer ⨾ number_code home.depth then one (W.binary W.i64 W.sub))" "(W.local_get frame_pointer ⨾ number_code (home.depth + 8) then one (W.binary W.i64 W.sub))"
run three_slots "padded passed = take 4 (passed ++ replicate 4 (a_number 0))" "padded passed = take 3 (passed ++ replicate 4 (a_number 0))"
run callee_frame_off "number_code (plan.size + 16) then one (W.binary W.i64 W.sub)" "number_code (plan.size + 8) then one (W.binary W.i64 W.sub)"
run spill_shifted "then spilled plan.size 0 (drop 6 laid.passed)" "then spilled plan.size 1 (drop 6 laid.passed)"
run check_ignores_frame "number_code (plan.size + margin + stack_limit)" "number_code (margin + stack_limit)"
run check_inverted "W.if W.plain (stops overflows) done" "W.if W.plain done (stops overflows)"
run result_saved_off "            (W.local_get frame_pointer ⨾ number_code result_depth
              then W.binary W.i64 W.sub ⨾ as_address then W.local_get result_local" "            (W.local_get frame_pointer ⨾ number_code (result_depth + 8)
              then W.binary W.i64 W.sub ⨾ as_address then W.local_get result_local"
run first_argument_not_kept "(entry_words 0 (in_arguments count) ++ own)" "(entry_words 1 (in_arguments count) ++ own)"
# Temporaries over the argument slots (first_temporary 7) are no error: the prologue keeps every
# argument word in the frame before a temporary is used, and the body reads them from there.
run temporaries_on_frame_pointer "first_temporary _ = 6" "first_temporary _ = 0"
run stub_returns "stub count = record { type = function_type count; locals = []; body = stops overflows }" "stub count = record { type = function_type count; locals = []; body = number_code 0 }"
run kept_off "W.local_set temporary ⨾ W.local_get frame_pointer ⨾ number_code home.depth" "W.local_set temporary ⨾ W.local_get frame_pointer ⨾ number_code (home.depth + 8)"
cp $T/Bodies.orig $F
cmp $T/Bodies.orig $F && echo restored
git status --short backend/src/Bodies.antt
