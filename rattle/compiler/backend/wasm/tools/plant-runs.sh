#!/bin/bash
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0

# tools/plant-runs.sh: plants one error at a time in how a function's locals are put into runs (`runs_of` in
# model/src/Encoder.antt), in a copy, and checks that the proof of `runs_declare` refuses it. The unchanged copy must pass first.
cd "$(dirname "$(realpath "$0")")/.."
antt=${ANTT:-${RATTLE:-$(cd ../../.. && pwd)}/build/cargo/release/antt}
base=out/planted-runs bad=0
rm -rf $base; mkdir -p $base; cp -r model $base/model
python3 - <<'X'
import json, os; p='out/planted-runs/model/antt-project.json'; d=json.load(open(p))
d['mounts']={k: os.path.normpath(os.path.join(os.path.abspath('model'), v)) for k, v in d['mounts'].items()}
open(p,'w').write(json.dumps(d,indent=2,ensure_ascii=False)+'\n')
X
run() {  # name, old text, new text
  cp model/src/Encoder.antt $base/model/src/Encoder.antt
  if [ "$1" != control ]; then python3 tools/plant.py $base/model/src/Encoder.antt "$2" "$3" || { echo "$1: not planted"; bad=1; return; }; fi
  if (cd $base/model && nice -n 15 "$antt" check --memory-limit 3GiB src/Encoder.antt) > $base/$1.log 2>&1; then
    if [ "$1" = control ]; then echo "control: passes"; else echo "$1: MISSED"; bad=1; fi
  elif [ "$1" = control ]; then echo "control: FAILS, see $base/control.log"; exit 1
  elif grep -q 'in `\(with_local_declares\|runs_declare\|by\)`' $base/$1.log; then echo "$1: refused"
  else echo "$1: FAILS for another reason, see $base/$1.log"; bad=1; fi
}
run control
run first_counts_none "with_local ty [] = [ (1, ty) ]" "with_local ty [] = [ (0, ty) ]"
run first_counts_two "with_local ty [] = [ (1, ty) ]" "with_local ty [] = [ (2, ty) ]"
runs="cond (same_ty ty next) ((suc count, next) ∷ rest) ((1, ty) ∷ (count, next) ∷ rest)"
run always_joined "$runs" "cond true ((suc count, next) ∷ rest) ((1, ty) ∷ (count, next) ∷ rest)"
run not_counted "$runs" "cond (same_ty ty next) ((count, next) ∷ rest) ((1, ty) ∷ (count, next) ∷ rest)"
run other_type "$runs" "cond (same_ty ty next) ((suc count, next) ∷ rest) ((1, next) ∷ (count, next) ∷ rest)"
run after_the_next "$runs" "cond (same_ty ty next) ((suc count, next) ∷ rest) ((count, next) ∷ (1, ty) ∷ rest)"
run next_dropped "$runs" "cond (same_ty ty next) ((suc count, next) ∷ rest) ((1, ty) ∷ rest)"
run one_dropped "runs_of (ty ∷ rest) = with_local ty (runs_of rest)" "runs_of (ty ∷ rest) = runs_of rest"
exit $bad
