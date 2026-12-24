#!/bin/bash
# Modified by d-rattle: the plants whose text had left the code are brought up to date.
# Plants errors in the statement code (backend/src/Bodies.antt), checks that the statement
# theorem (backend/src/Proof/Structure.antt) refuses each, and puts the file back.
# Run it through `heavy low 4`. abort_wrong_host is expected to pass here: the statement theorem does
# not say which host a stop calls. The final claim does (PlatformSafety's `reported`), and the full
# check (`./check.sh backend`) refuses it there.
R=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d)
cd "$R"
F=backend/src/Bodies.antt
cp $F $T/Bodies.orig
run() {
  name="$1"; shift
  cp $T/Bodies.orig $F
  python3 "$R/tools/plant.py" $F "$1" "$2" || { echo "$name: PLANT FAILED"; return; }
  out=$(LIMIT=110 ./check.sh backend src/Proof/Structure.antt 2>&1)
  code=$?
  first=$(echo "$out" | grep -m1 "error\|Mismatch\|rejected\|Refused\|: [A-Z][A-Za-z]*:" | cut -c1-200)
  echo "$name: exit $code :: $first"
}
run exit_off_by_one "some (one (W.br (depth - 1 - target)))" "some (one (W.br (depth - target)))"
run cond_arms_swapped "some (test then W.eqz W.i64 ⨾ W.if W.plain when_false when_true ⨾ done)" "some (test then W.eqz W.i64 ⨾ W.if W.plain when_true when_false ⨾ done)"
run cond_no_eqz "some (test then W.eqz W.i64 ⨾ W.if W.plain when_false when_true ⨾ done)" "some (test then W.if W.plain when_false when_true ⨾ done)"
run loop_wrong_branch "some (one (W.loop W.plain (inner then one (W.br 0))))" "some (one (W.loop W.plain (inner then one (W.br 1))))"
run block_wrong_exit "        inner ← run_body result body top (suc depth) (depth ∷ exits)
        some (one (W.block W.plain inner))" "        inner ← run_body result body top (suc depth) (suc depth ∷ exits)
        some (one (W.block W.plain inner))"
run arm_wrong_depth "        when_false ← run_arms result rest is_long bits top (suc depth) exits" "        when_false ← run_arms result rest is_long bits top depth exits"
run late_method_skipped "        | some _ ↦ some (stops overflows)" "        | some _ ↦ some done"
run abort_wrong_host "trap_host user_abort = panics" "trap_host user_abort = overflows"
cp $T/Bodies.orig $F
cmp $T/Bodies.orig $F && echo restored
git status --short backend/src/Bodies.antt
