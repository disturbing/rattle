#!/bin/bash
# Added by d-rattle. Plants errors in how a float operation or a cast reads an operand of fewer than 8 bytes
# (`own_word` and `operand_pushed` in backend/src/Bodies.antt): a wrong width or place, another operand, a wrong
# choice. Checks that the proof (backend/src/Proof/Passing.antt and its users) refuses each while Bodies.antt itself
# still checks, and puts the file back.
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
  out=$(LIMIT=110 ./check.sh backend src/Proof/FloatUnary.antt 2>&1)
  code=$?
  first=$(echo "$out" | grep -v DependsOnUnadmitted | grep -m1 "src/[A-Za-z/]*.antt:[0-9]*:[0-9]*: [A-Z][A-Za-z]*:" | cut -c1-200)
  if [ $code = 0 ] || [ -z "$first" ]; then echo "$name: NOT REFUSED (exit $code)"; bad=1; else echo "$name: refused, exit $code :: $first"; fi
}
# Control: the unplanted files pass, so a refusal below is the plant's.
if LIMIT=600 ./check.sh backend src/Proof/FloatUnary.antt > $T/control.out 2>&1; then echo "control: passes"; else echo "control: FAILS"; bad=1; fi
own="bind (plan.home local) λ home. bind (width_for home.size) λ w. some (load w (below home.depth))"
run always_a_byte "$own" "bind (plan.home local) λ home. bind (width_for home.size) λ w. some (load Bits8 (below home.depth))"
run next_byte "$own" "bind (plan.home local) λ home. bind (width_for home.size) λ w. some (load w (below (home.depth - 1)))"
run its_address "$own" "bind (plan.home local) λ home. bind (width_for home.size) λ w. some (below home.depth)"
run width_off "$own" "bind (plan.home local) λ home. bind (width_for (home.size - 1)) λ w. some (load w (below home.depth))"
run constant_is_zero "own_word (Operand.constant _ _) = none" "own_word (Operand.constant _ _) = some (Words_number 0)"
run left_for_right "second' ← float_pushed f b second" "second' ← float_pushed f a second"
run not_made_a_float "| none ↦ bind (operand_pushed a it) λ code. some (code then to_float f)" "| none ↦ operand_pushed a it"
cp $T/Bodies.orig $F
cmp $T/Bodies.orig $F && echo restored
git status --short $F
exit $bad
