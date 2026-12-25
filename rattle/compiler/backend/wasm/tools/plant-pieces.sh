#!/bin/bash
# Added by d-rattle. Plants errors in how the data is cut into pieces between long runs of zeros
# (`before` and `pieces_of` in backend/src/Program.antt). Checks that the proof (backend/src/Proof/Pieces.antt)
# refuses each while Program.antt itself still checks, and puts the file back.
R=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d)
cd "$R"
F=backend/src/Program.antt
cp $F $T/Program.orig
bad=0
run() {
  name="$1" wanted="$2"; shift 2
  cp $T/Program.orig $F
  python3 "$R/tools/plant.py" $F "$1" "$2" || { echo "$name: PLANT FAILED"; bad=1; return; }
  LIMIT=110 ./check.sh backend src/Program.antt > $T/code.out 2>&1 || { echo "$name: PLANT DOES NOT COMPILE"; bad=1; return; }
  out=$(LIMIT=110 ./check.sh backend src/Proof/Pieces.antt 2>&1)
  code=$?
  first=$(echo "$out" | grep -v DependsOnUnadmitted | grep -m1 "src/[A-Za-z/]*.antt:[0-9]*:[0-9]*: [A-Z][A-Za-z]*:" | cut -c1-200)
  if [ "$wanted" = passes ]; then
    if [ $code = 0 ]; then echo "$name: passes, as it should"; else echo "$name: REFUSED (exit $code) :: $first"; bad=1; fi
  elif [ $code = 0 ] || [ -z "$first" ]; then echo "$name: NOT REFUSED (exit $code)"; bad=1
  else echo "$name: refused, exit $code :: $first"; fi
}
zeros="contents = byte ∷ replicate (next.start - suc start) 0 ++ next.contents"
# Not errors: the text as it is, and another length for the shortest gap, which changes only the size.
run unchanged passes "shortest_gap = 16" "shortest_gap = 16"
run other_gap passes "shortest_gap = 16" "shortest_gap = 9"
# Bytes left out, or in the wrong place
run ones_left_out refused "cond (eqb byte 0) (pieces_of" "cond (leb byte 1) (pieces_of"
run no_zeros_between refused "$zeros" "contents = byte ∷ next.contents"
run a_zero_too_few refused "$zeros" "contents = byte ∷ replicate (next.start - suc (suc start)) 0 ++ next.contents"
run a_zero_too_many refused "$zeros" "contents = byte ∷ replicate (next.start - start) 0 ++ next.contents"
run filled_with_ones refused "$zeros" "contents = byte ∷ replicate (next.start - suc start) 1 ++ next.contents"
run joined_starts_late refused $'(record {\n        start = start;' $'(record {\n        start = suc start;'
run next_dropped refused "(record { start = start; contents = [ byte ] } ∷ next ∷ later)" "(record { start = start; contents = [ byte ] } ∷ later)"
run last_starts_late refused "before start byte [] = [ record { start = start;" "before start byte [] = [ record { start = suc start;"
run rest_not_moved refused "(before start byte (pieces_of (suc start) rest))" "(before start byte (pieces_of start rest))"
run zero_not_counted refused "cond (eqb byte 0) (pieces_of (suc start) rest)" "cond (eqb byte 0) (pieces_of start rest)"
cp $T/Program.orig $F
cmp $T/Program.orig $F && echo restored
git status --short $F
exit $bad
