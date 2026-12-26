#!/bin/bash
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0

# tools/plant-choices.sh: a layout says which homes a function keeps in locals and which function is a stub
# (`Choice` in backend/src/Bodies.antt). Plants one error at a time, in a copy, in what makes any such choice safe,
# and checks that the proof refuses it. An error is planted in `compiled_with` and in what `Proof/Functions.antt`
# says that `compiled_with` checked, so that the refusal comes from a proof that needs the check, and not from
# `compiled_facts`, which only reads it. The unchanged copy must pass first. `tests/choices.py` is the other half: it gives
# false choices to the backend as it is.
cd "$(dirname "$(realpath "$0")")/.."
antt=${ANTT:-${RATTLE:-$(cd ../../.. && pwd)}/build/cargo/release/antt}
base=out/planted-choices bad=0
rm -rf $base; mkdir -p $base; cp -r backend $base/backend
python3 - <<'X'
import json, os; p='out/planted-choices/backend/antt-project.json'; d=json.load(open(p))
d['mounts']={k: os.path.normpath(os.path.join(os.path.abspath('backend'), v)) for k, v in d['mounts'].items()}
open(p,'w').write(json.dumps(d,indent=2,ensure_ascii=False)+'\n')
X
to=$base/backend/src
run() {  # name, then old and new text for each of the places
  local name=$1 out=$base/$1.log; shift
  cp backend/src/Bodies.antt $to/Bodies.antt; cp backend/src/Proof/Functions.antt $to/Proof/Functions.antt
  while [ $# -gt 0 ]; do
    python3 tools/plant.py $to/$1 "$2" "$3" || { echo "$name: not planted"; bad=1; return; }
    shift 3
  done
  if (cd $base/backend && nice -n 15 "$antt" check -j "${JOBS:-1}" --memory-limit 6GiB src/Proof/Functions.antt) > $out 2>&1; then
    if [ $name = control ]; then echo "control: passes"; else echo "$name: MISSED"; bad=1; fi
    return
  fi
  if [ $name = control ]; then echo "control: FAILS, see $out"; exit 1; fi
  # The declaration of the first error.
  local at; at=$(grep -v 'note:\|warning:\|DependsOnUnadmitted' $out | grep -o 'src/Proof/[A-Za-z]*\.antt:[0-9]*:[0-9]*: .*' | grep -m1 -o 'in `[a-z_]*`')
  case $at in
  "" | *compiled_facts*) echo "$name: FAILS for another reason ($at), see $out"; bad=1 ;;
  *) echo "$name: refused $at" ;;
  esac
}
B=Bodies.antt F=Proof/Functions.antt
homes="valid homes && inside_homes plan.homes_end own && numbered_from (first_temporary count) own"
said="(valid (B.with_address kept (B.entry_words 0 (B.in_arguments (length mf.parameters)) ++ own))
            && inside_homes plan.homes_end own && B.numbered_from (first_temporary (length mf.parameters)) own) ≡ true"
read="(valid (B.with_address kept (B.entry_words 0 (B.in_arguments count) ++ homes))
                && inside_homes plan.homes_end homes && B.numbered_from (first_temporary count) homes)"
run control
run homes_overlap $B "$homes" "inside_homes plan.homes_end own && numbered_from (first_temporary count) own" \
  $F "$said" "(inside_homes plan.homes_end own && B.numbered_from (first_temporary (length mf.parameters)) own) ≡ true" \
  $F "$read" "(inside_homes plan.homes_end homes && B.numbered_from (first_temporary count) homes)"
run homes_outside $B "$homes" "valid homes && numbered_from (first_temporary count) own" \
  $F "$said" "(valid (B.with_address kept (B.entry_words 0 (B.in_arguments (length mf.parameters)) ++ own))
            && B.numbered_from (first_temporary (length mf.parameters)) own) ≡ true" \
  $F "$read" "(valid (B.with_address kept (B.entry_words 0 (B.in_arguments count) ++ homes))
                && B.numbered_from (first_temporary count) homes)"
run any_local $B "$homes" "valid homes && inside_homes plan.homes_end own" \
  $F "$said" "(valid (B.with_address kept (B.entry_words 0 (B.in_arguments (length mf.parameters)) ++ own))
            && inside_homes plan.homes_end own) ≡ true" \
  $F "$read" "(valid (B.with_address kept (B.entry_words 0 (B.in_arguments count) ++ homes))
                && inside_homes plan.homes_end homes)"
# The prologue stores the result's address nowhere, though it isn't kept in its parameter.
run address_lost $B "(not (fits_two_words bytes) && not kept) count" "false count" \
  $F "(not (fits_two_words (type_size setting.program.declarations result)) && not kept) (length mf.parameters)" "false (length mf.parameters)" \
  $F "(not (fits_two_words n) && not kept)" "false"
run no_locals $B "locals = promoted_types own ++ words temporaries;" "locals = words temporaries;" \
  $F "pub same_locals : fw.locals ≡ B.promoted_types own ++ B.words temporaries" "pub same_locals : fw.locals ≡ B.words temporaries"
run stub_goes_on $B "locals = []; body = stops overflows }" "locals = []; body = number_code 0 then number_code 0 then done }"
run stub_panics $B "locals = []; body = stops overflows }" "locals = []; body = stops panics }"
exit $bad
