#!/bin/bash
# Modified by d-rattle: the plants whose text had left the code are brought up to date.
# tools/plant-words.sh: plants one error at a time in a copy of the backend's word code and checks
# the word theorem (backend/src/Proof/WordCode.antt) against it. The unchanged copy must pass first.
# It needs about 4 GiB.
cd "$(dirname "$(realpath "$0")")/.."; base=out/planted
R=${RATTLE:-$(cd .. && pwd)/ext/rattle/rattle}
rm -rf $base; mkdir -p $base; cp -r backend $base/backend
python3 - <<'X'
import json, os; p='out/planted/backend/antt-project.json'; d=json.load(open(p))
d['mounts']={k: os.path.normpath(os.path.join(os.path.abspath('backend'), v)) for k, v in d['mounts'].items()}
open(p,'w').write(json.dumps(d,indent=2,ensure_ascii=False)+'\n')
X
plant() {  # name, old text, new text
  cp backend/src/Words.antt $base/backend/src/Words.antt
  python3 -c "
import sys; p='$base/backend/src/Words.antt'; s=open(p).read(); old=sys.argv[1]; new=sys.argv[2]
assert s.count(old)==1, old; open(p,'w').write(s.replace(old,new))" "$2" "$3" || { echo "$1: not planted"; return; }
  if (cd $base/backend && ANTT_CACHE_DIR=$PWD/../cache timeout 300 nice -n 15 "${ANTT:-$R/build/cargo/release/antt}" check -j 4 --memory-limit 2GiB src/Proof/WordCode.antt > ../$1.log 2>&1); then
    if [ "$1" = baseline ]; then echo "baseline: passes"; else echo "$1: MISSED"; fi
  else [ "$1" = baseline ] && { echo "baseline: FAILS, see $base/baseline.log"; exit 1; }; echo "$1: caught ($(grep -m1 -o 'in `[a-z_]*`' $base/$1.log))"; fi
}
plant baseline "abbrev pub temporaries : ℕ" "abbrev pub temporaries : ℕ"
plant subtract_as_add "binary_code subtract = some (one (W.binary W.i64 W.sub))" "binary_code subtract = some (one (W.binary W.i64 W.add))"
plant signed_less_unsigned "binary_code is_less = some (test_code (W.lt W.signed))" "binary_code is_less = some (test_code (W.lt W.unsigned))"
plant shift_signed_unsigned "binary_code shift_right_signed = some (one (W.binary W.i64 (W.shr W.signed)))" "binary_code shift_right_signed = some (one (W.binary W.i64 (W.shr W.unsigned)))"
plant below_adds "some (W.local_get frame_pointer ⨾ number_code offset then one (W.binary W.i64 W.sub))" "some (W.local_get frame_pointer ⨾ number_code offset then one (W.binary W.i64 W.add))"
plant mask_short "mask Bits16 = 2 ^ 16 - 1" "mask Bits16 = 2 ^ 15 - 1"
plant choose_swapped "some (test' then W.eqz W.i64 ⨾ W.if gives b' a' ⨾ done)" "some (test' then W.eqz W.i64 ⨾ W.if gives a' b' ⨾ done)"
plant load_signed "load_code w address in_memory = address >> some (as_address then one (W.load W.i64 (width_of w) W.unsigned 0))" "load_code w address in_memory = address >> some (as_address then one (W.load W.i64 (width_of w) W.signed 0))"
plant sign_extend_wrong "unary_code (sign_extend_from w) = one (W.change (W.extend_low W.i64 (width_of w)))" "unary_code (sign_extend_from w) = one (W.change (W.extend_low W.i32 (width_of w)))"
plant clz_as_ctz "unary_code leading_zeros = one (W.unary W.i64 W.clz)" "unary_code leading_zeros = one (W.unary W.i64 W.ctz)"
plant thread_from_image "word_code thread_pointer = some (number_code frame.thread)" "word_code thread_pointer = some (number_code frame.image)"
