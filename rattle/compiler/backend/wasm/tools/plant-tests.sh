#!/bin/bash
# Added by d-rattle. Plants errors in the tests that take a comparison (`run_pair` in backend/src/Bodies.antt): a
# wrong comparison, arms or flags swapped, a test of another home. Checks that the proof
# (backend/src/Proof/{Tested,Structure}.antt) refuses each while Bodies.antt itself still checks, and puts the
# file back.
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
  out=$(LIMIT=600 ./check.sh backend src/Proof/Structure.antt 2>&1)
  code=$?
  first=$(echo "$out" | grep -v DependsOnUnadmitted | grep -m1 "src/[A-Za-z/]*.antt:[0-9]*:[0-9]*: [A-Z][A-Za-z]*:" | cut -c1-200)
  if [ $code = 0 ] || [ -z "$first" ]; then echo "$name: NOT REFUSED (exit $code)"; bad=1; else echo "$name: refused, exit $code :: $first"; fi
}
# Control: the unplanted files pass, so a refusal below is the plant's.
if LIMIT=600 ./check.sh backend src/Proof/Structure.antt > $T/control.out 2>&1; then echo "control: passes"; else echo "control: FAILS"; bad=1; fi
# The comparison
run signed_as_unsigned "comparison Mini.is_less = some (W.lt W.signed)" "comparison Mini.is_less = some (W.lt W.unsigned)"
run below_as_at_most "comparison Mini.is_below = some (W.lt W.unsigned)" "comparison Mini.is_below = some (W.le W.unsigned)"
run equal_as_unequal "comparison is_equal = some W.eq" "comparison is_equal = some W.ne"
run operands_swapped "some ((left then right then W.compare W.i64 compare" "some ((right then left then W.compare W.i64 compare"
run opposite_ignored "| some inner ↦ compared_word depth true inner" "| some inner ↦ compared_word depth false inner"
# The arms, and the flag that each sets
run arms_swapped "(cond it.opposite (set_true then when_true) (set_false then when_false))" "(cond it.opposite (set_false then when_false) (set_true then when_true))"
run flags_swapped "set_true ← command_code frame temporary (store_flag it.depth 1)" "set_true ← command_code frame temporary (store_flag it.depth 0)"
run flag_is_two "set_true ← command_code frame temporary (store_flag it.depth 1)" "set_true ← command_code frame temporary (store_flag it.depth 2)"
run flag_not_set "(cond it.opposite (set_true then when_true) (set_false then when_false))" "(cond it.opposite (set_true then when_true) when_false)"
# What is tested, and what follows
run another_home "reads_home depth (load Bits8 (below other)) = eqb depth other" "reads_home depth (load Bits8 (below other)) = true"
run reads_memory "only_if (framed a && framed b) (record" "only_if true (record"
run rest_dropped "          ⨾ done) then later)" "          ⨾ done) then done)"
cp $T/Bodies.orig $F
cmp $T/Bodies.orig $F && echo restored
git status --short $F
exit $bad
