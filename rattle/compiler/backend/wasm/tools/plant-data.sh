#!/bin/bash
# Plants errors in the code for `with_storage` (backend/src/Bodies.antt) and in the link's layout
# (backend/src/Program.antt), checks that their theorems (backend/src/Proof/Storage.antt and
# backend/src/Proof/Linking.antt) refuse each, and puts the files back.
# Run it through `heavy low 8`; ONLY="NAME …" runs only those.
R=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d)
cd "$R"
B=backend/src/Bodies.antt
P=backend/src/Program.antt
cp $B $T/Bodies.orig
cp $P $T/Program.orig
run() {
  name="$1"; file="$2"; proof="$3"; shift 3
  [ -z "${ONLY:-}" ] || [[ " $ONLY " == *" $name "* ]] || return
  cp $T/Bodies.orig $B
  cp $T/Program.orig $P
  python3 "$R/tools/plant.py" $file "$1" "$2" || { echo "$name: PLANT FAILED"; return; }
  out=$(LIMIT=110 ./check.sh backend src/Proof/$proof.antt 2>&1)
  code=$?
  first=$(echo "$out" | grep -m1 "error\|Mismatch\|rejected\|Refused\|: [A-Z][A-Za-z]*:" | cut -c1-200)
  echo "$name: exit $code :: $first"
}
# Storage
run unchanged $B Storage "first_own = 9" "first_own = 9"
run body_at_old_top $B Storage "rest ← run_body result body begun.1 depth exits" "rest ← run_body result body top depth exits"
run pointer_home_off $B Storage "command ← set (object (below home.depth) home.type) (of_word at.1)" "command ← set (object (below (home.depth + 8)) home.type) (of_word at.1)"
run limit_unchecked $B Storage "_ ← only_if (leb at.0 plan.limit && ltb 0 align) tt" "_ ← only_if (ltb 0 align) tt"
run block_overlaps $B Storage "let at = storage_at context top bytes align" "let at = storage_at context (top - 8) bytes align"
run block_short $B Storage "let at = storage_at context top bytes align" "let at = storage_at context top (bytes - 1) align"
# The link
run link_unchanged $P Linking "numbered (suc start) rest" "numbered (suc start) rest"
run numbered_from_one $P Linking "(numbered 0 layout.callees leaf)" "(numbered 1 layout.callees leaf)"
run numbered_skips $P Linking "numbered (suc start) rest" "numbered (suc (suc start)) rest"
run helpers_twice $P Linking "functions = helpers ++ functions_of frame layout.callees;" "functions = helpers ++ helpers ++ functions_of frame layout.callees;"
run first_own_off $B Linking "first_own = 9" "first_own = 10"
cp $T/Bodies.orig $B
cp $T/Program.orig $P
cmp $T/Bodies.orig $B && cmp $T/Program.orig $P && echo restored
git status --short $B $P
