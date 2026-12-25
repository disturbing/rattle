#!/bin/bash
# Added by d-rattle. Plants errors in the copies that fill an array (`doubled` in backend/src/Words.antt): parts
# that overlap, an element too few or too many, a wrong count or place. Checks that the proof
# (backend/src/Proof/{Commands,Promoting}.antt) refuses each while Words.antt itself still checks, and puts the
# file back.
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
part="next_part total have = cond (leb have (total - have)) have (total - have)"
call="doubled (size * count) t (size * count) size"
next="doubled fuel t total (have + next_part total have)"
# Parts that overlap: all of the rest at once
run overlap "$part" "next_part total have = total - have"
run past_the_end "$part" "next_part total have = have"
# The whole
run one_element_short "$call" "doubled (size * count) t (size * count - size) size"
run one_element_more "$call" "doubled (size * count + size) t (size * count + size) size"
run count_for_size "$call" "doubled (size * count) t (size * count) count"
run too_few_copies "$call" "doubled 3 t (size * count) size"
run stops_early "= cond (leb total have) done" "= cond (leb total (have + 1)) done"
# One copy
run count_off_by_one "W.const (i32_of (count % 2 ^ 32)) ⨾ W.memory_copy ⨾ done
" "W.const (i32_of ((count - 1) % 2 ^ 32)) ⨾ W.memory_copy ⨾ done
"
run wrong_place "W.local_get t ⨾ number_code have then" "W.local_get t ⨾ number_code (have + 1) then"
run skips_a_byte "$next" "doubled fuel t total (have + next_part total have + 1)"
cp $T/Words.orig $F
cmp $T/Words.orig $F && echo restored
git status --short $F
exit $bad
