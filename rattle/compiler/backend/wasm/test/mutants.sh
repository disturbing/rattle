#!/bin/bash
# mutants.sh: plants one error at a time in a copy of the model, and checks that the comparison
# with the engine notices. Needs about a second for each.
cd "$(dirname "$0")/.." || exit 1
only=" $* "  # the names to try; all of them if none is given
mutant() { # NAME FILE FROM TO
  [[ $only =~ ^\ *$ || $only == *" $1 "* ]] || return
  local d; d=$PWD/out/mutant-$1
  rm -rf "$d" && mkdir -p "$d" && cp -r model "$d/model"
  # The proof is about the model as it was; a mutant only runs.
  sed -i '/pub mod Sound/d' "$d/model/src/Lib.antt" && rm "$d/model/src/Sound.antt"
  grep -qF -- "$3" "$d/model/src/$2" || { echo "$1: no such text"; return; }
  FROM=$3 TO=$4 perl -0pi -e 's/\Q$ENV{FROM}\E/$ENV{TO}/' "$d/model/src/$2"
  MODEL=$d/model OUT=$d nice -n 15 node test/differential.mjs 1000 "${COUNT:-150}" >"$d/log" 2>&1
  if tail -1 "$d/log" | grep -q '"failures":0,'; then 
    # Rounding errors are rare in random programs, so the official suite's float files have a second look.
    MODEL=$d/model OUT=$d nice -n 15 node test/official.mjs f32 f64 conversions >"$d/suite.log" 2>&1
    if [[ $1 == unchanged ]]; then echo "$1: agrees"
    elif grep -q '"broken"' "$d/suite.log" || [[ $(grep -c '"failures":' "$d/suite.log") != 3 ]]; then echo "$1: broken: $(head -c 300 "$d/suite.log")"
    elif grep -q '"failures":\["' "$d/suite.log"; then echo "$1: caught by the official suite"
    else echo "$1: MISSED"; fi
  elif tail -1 "$d/log" | grep -q '"failures":'; then echo "$1: caught ($(tail -1 "$d/log" | grep -o '"failures":[0-9]*'))"
  else echo "$1: broken: $(head -c 300 "$d/log")"; fi
}
turn() { while (($(jobs -rp | wc -l) >= ${JOBS:-4})); do wait -n; done; }  # JOBS at a time
# A planted error is only noticed if the model as it is agrees with the engine on the same programs.
mutant unchanged Numbers.antt 'from ' 'from '
grep -q '"failures":0,' out/mutant-unchanged/log || { echo "the unchanged model already disagrees"; tail -c 600 out/mutant-unchanged/log; exit 1; }
mutant shift-amount Numbers.antt 'a * 2 ^ (b % n) % 2 ^ n' 'a * 2 ^ (b % (2 * n)) % 2 ^ n' & turn
mutant signed-shift Numbers.antt 'shifted_right signed n a k =' 'shifted_right signed n a k = a / 2 ^ k
unused_shift : (n a k : ℕ) → ℕ
unused_shift n a k =' & turn
mutant min-by-minus-one Numbers.antt '(cond (eqb q (2 ^ (n - 1))) none (some q))' '(some q)' & turn
mutant signed-order Numbers.antt 'key signed n a = (a + 2 ^ (n - 1)) % 2 ^ n' 'key signed n a = a' & turn
mutant remainder-sign Numbers.antt 'cond (is_negative n a) (negated n r) r' 'r' & turn
mutant count-zeros Numbers.antt 'unary_bits ctz n a = run_length n' 'unary_bits ctz n a = run_length (n - 1)' & turn
mutant wrapping-address Interpreter.antt 'is_inside s.store.memory (address + offset) (size_of w)' 'is_inside s.store.memory ((address + offset) % 2 ^ 32) (size_of w)' & turn
mutant bound-off-by-one Memory.antt 'leb (address + size) (memory.pages * page_size)' 'leb (address + size) (memory.pages * page_size + 1)' & turn
mutant grow-result Interpreter.antt '(i32_of s.store.memory.pages ∷ vs))
        (finished' '(i32_of (s.store.memory.pages + more) ∷ vs))
        (finished' & turn
mutant select-order Interpreter.antt '(cond (eqb c 0) b a ∷ vs)' '(cond (eqb c 0) a b ∷ vs)' & turn
# A wrong jump can make a program run for very long, so this one gets few programs.
COUNT=12 mutant table-default Interpreter.antt 'get_or depths c last' 'get_or depths c (last + 1)' & turn
mutant indirect-type Interpreter.antt 'cond (same_type (type_of f) type) (perform h m fuel s vs (call x)) (trapping s.store)' 'perform h m fuel s vs (call x)' & turn
mutant zero-sign Floats.antt '(is_sign_negative a || is_sign_negative b)' '(is_sign_negative a && is_sign_negative b)' & turn
mutant nearest-ties Floats.antt 'A.ties_even' 'A.ties_away' & turn
mutant single-rounding Floats.antt 'float_operand to from a = is_float to (is_quiet_enough from a) (rounded (format to)' 'float_operand to from a = is_float to (is_quiet_enough from a) (rounded (format from)' & turn
mutant truncation-bound Floats.antt 'cond negative (cond (leb whole (2 ^ (n - 1)))' 'cond negative (cond (ltb whole (2 ^ (n - 1)))' & turn
mutant saturation-bound Floats.antt 'bound n unsigned negative = cond negative 0 (2 ^ n - 1)' 'bound n unsigned negative = cond negative 0 (2 ^ n - 2)' & turn
mutant nan-lost Floats.antt 'float_unary_of ty neg a = bits (signed_as ty (not (is_minus ty a)) a)' 'float_unary_of ty neg a = bits (signed_as ty (is_minus ty a) a)' & turn
mutant copy-overlap Memory.antt '(bytes (from + (other - to)))' '(bytes (from + (other - to) % 8))' & turn
mutant low-sign Floats.antt '(extend signed (width_bits w) (width ty) (a % 2 ^ width_bits w))' '(extend unsigned (width_bits w) (width ty) (a % 2 ^ width_bits w))' & turn
mutant host-order Interpreter.antt '(finished (answered s x arguments reply.results reply.received)' '(finished (answered s 0 arguments reply.results reply.received)' & turn
mutant valid-tee Valid.antt 'passes [ ty ] [ ty ] t' 'takes ty t' & turn
mutant valid-select Valid.antt 'selected (some a) b = only_if (suits b a) (some a)' 'selected (some a) b = some (some a)' & turn
mutant valid-leftover Valid.antt '_ ∷ _ ↦ false ]' '_ ∷ _ ↦ true ]' & turn
wait
