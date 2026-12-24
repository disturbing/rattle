#!/bin/bash
# wasm.sh NAME FILE: compiles a one-file Rattle program, with the standard library, to
# out/wasm/NAME/NAME.wasm with this repository's backend.
#
# Its steps: the program's whole MIR, by our copy of `listing`; its items, as
# modules (by Rattle's bootstrap/recheck/quote.awk, read from the checkout); a check of those; a
# survey of what is needed, as Rattle's bootstrap/assemble.sh does it (Apache-2.0, Anthropic PBC), by
# its modules.sh; and then the module, by WasmBackend.Program. Set JOBS and JOB_MEMORY (GiB a job) to
# fit the memory that `heavy` gave.
set -euo pipefail
shopt -s inherit_errexit
here=$(cd "$(dirname "$(realpath "$0")")/.." && pwd)
R=${RATTLE:-$(cd "$here/.." && pwd)/ext/rattle/rattle}
name=$1 file=$(realpath "$2")
out=$here/out/wasm/$name
export JOBS=${JOBS:-2} JOB_MEMORY=${JOB_MEMORY:-3} ANTT=${ANTT:-$R/build/cargo/release/antt}
mkdir -p "$out" && cd "$out"
step() { echo "$name: $* ($SECONDS s)" >&2; }

step "MIR"
# MIR=FILE takes the whole program's MIR from FILE instead, such as what a verdict wrote with `--mir`
# (tools/verified.sh), so that the crates compiled are the ones that the verdict verified.
if [ -n "${MIR:-}" ]; then cp "$MIR" "$out/whole.mir"
else "$here/tools/mir.sh" "$name" "$file" "$out/whole.mir" > mir.log 2>&1 || { cat mir.log >&2; exit 1; }; fi
# OPTIMIZE=1 runs Rattle's O3 passes over the whole program first (`listing optimize`: the MIR
# optimizer, recursion into loops, folding loads of statics, pruning), and the backend compiles
# what they give. `Proof.PlatformOptimized` then carries the claim of the crates as written over to
# the module, given that the passes ensure what they say (its header names them). The backend
# then compiles the functions with their panics' values sunk into the branches that use them
# (`WasmBackend.Sinking`), and with the tests that earlier ones decide dropped (`WasmBackend.Checks`),
# both computed here, and `module_meets_claim_checked` covers that too.
indexed='with_inputs indices'
if [ "${OPTIMIZE:-0}" = 1 ]; then
  indexed='checked_indices (sunk_indices (with_inputs indices))'
  step "optimizing"
  mv whole.mir written.mir
  "$here/ext/tools/listing" optimize "$JOBS" < written.mir > whole.mir 2> optimize.log || { cat optimize.log >&2; exit 1; }
fi
"$here/tools/terms.sh" whole.mir listing
main=$(od -An -tu8 -j4 -N8 --endian=little whole.mir | tr -d ' ')
depth=$(od -An -tu4 -N4 --endian=little whole.mir | tr -d ' ')
# Every crate's items, so that the program is the one that Rattle's `link` gives of them. PRUNE=1 keeps
# only what `main` reaches, for a quicker build and a smaller module, but the backend's theorem is then
# about the pruned crates, which nothing verifies.
if [ "${PRUNE:-0}" = 1 ]; then python3 "$here/tools/prune.py" "$main" listing cut; else cp listing cut; fi

step "modules"
rm -rf src cache Survey* Step* _* items stubs seen new calls errors again Bytes Bytes.log Laid callees callees_all datums own_stubs
mkdir src
cp "$R/bootstrap/recheck/Terms.antt" src/
printf 'pub mod Terms\npub mod Whole\n' > src/Lib.antt
awk -v crates="$(grep -oE '^"Quoted-[0-9]+.code' cut | tr -d '"' | paste -sd' ')" \
  -v terms=RattleGenerated.Terms -f "$R/bootstrap/recheck/quote.awk" cut
# Linux's loader gives a program with no arguments and no environment three statics, which go
# after the crates' (`WasmBackend.Loading`).
printf '%s\n' 2000 2002 2001 >> statics
for it in Crates Indices Statics Checked; do
  grep -qx "pub mod $it" src/Lib.antt || echo "pub mod $it" >> src/Lib.antt
done
{ printf 'from Prim.Native.Nat use ℕ\nfrom std.List use List, [], ◌∷◌\n\nabbrev pub value : List ℕ\nvalue = '
  while read -r it; do printf '%s ∷ ' "$it"; done < statics; echo '[]'; } > src/Statics.antt
# What `Proof.PlatformLoader` needs of the build, by computing: the program that the backend
# compiles is the crates' as Rattle's `link` gives it, with the loader's statics.
cat > src/Checked.antt << 'END'
from Build.Crates use value as crates
from Build.Indices use value as indices
from Build.Statics use value as statics
from Build.Whole use limits, main
from RattleMini.Index use find
from WasmBackend.Loading use AreIndices, with_inputs
from std.Path use refl

pub are_indices : AreIndices limits crates (with_inputs indices) main statics
unfolding find
are_indices =
    record { types = refl; impls = refl; functions = refl; thread_locals = refl; statics = refl }
END
cat > src/Whole.antt << END
from Build.Indices use value as indices
from Prim.Native.Nat use ℕ
from RattleLanguage.Limits use CompilationConfig
from RattleMini.Index use source_of
from RattleMini.Source use Source
from WasmBackend.Loading use with_inputs
from WasmBackend.Sinking use sunk_indices
from WasmBackend.Checks use checked_indices

abbrev pub limits : CompilationConfig
limits = record { max_type_depth = $depth }

abbrev pub main : ℕ
main = $main

abbrev pub value : Source
value = source_of limits ($indexed) main
END
python3 - "$here" "$R" << 'END'
import json, os, sys
here, rattle = sys.argv[1], sys.argv[2]
backend = os.path.join(here, 'backend')
mounts = {k: os.path.normpath(os.path.join(backend, v))
          for k, v in json.load(open(os.path.join(backend, 'antt-project.json')))['mounts'].items()}
mounts['WasmBackend'] = os.path.join(here, 'backend')
mounts['RattleGenerated'] = os.path.join(rattle, 'logic/generated')
json.dump({'name': 'Build', 'mounts': dict(sorted(mounts.items())),
           'native-extensions': ['nat', 'char', 'string']}, open('antt-project.json', 'w'), indent=2)
END
export ANTT_CACHE_DIR=$out/cache
nice -n 15 "$ANTT" check -j "$JOBS" --memory-limit "${JOB_MEMORY}GiB" src/Checked.antt > check.log 2>&1 ||
  { tail -40 check.log >&2; exit 1; }

step "survey"
{ cat "$R/bootstrap/imports"; echo 'from WasmBackend.Program use Layout, bytes_in_pieces'; } > imports
export imports=$out/imports
source "$R/bootstrap/modules.sh"
survey() {
  echo "$2" | evaluate "$1" 'List String' "${@:3}"
  tr ';' '\n' < "$1" | grep -oE '(needs|code|stub|missing|constant|data|zeros|local) [^"]*[^" ]' > "$1.lines" || [ $? = 1 ]
}
survey_batch() { survey "Survey$1" "survey Whole [ $(paste -sd, "$1") ]" Whole; }
export -f survey survey_batch
survey SurveyMain "first_need Whole" Whole
[ ! -s statics ] || sed 's/^/needs static_item /' statics > SurveyStatics.lines
: > seen
for ((round = 1000; ; round++)); do
  sed -n 's/^needs //p' Survey*.lines | sort -u | comm -23 - seen > new
  [ -s new ] || break
  count=$(wc -l < new)
  step "survey of $count items"
  sort -o seen seen new
  lines=$(((count + JOBS - 1) / JOBS))
  split --lines=$((lines < 40 ? 40 : lines > 300 ? 300 : lines)) new "_${round}_"
  printf '%s\n' "_${round}_"* | each survey_batch
done
cat Survey*.lines | grep -v '^needs' | sort -u | sort -s -k2,2n > items
if grep '^missing' items | cut -d' ' -f6- | sed 's/^/error: the program needs, and has no MIR or layout for, /' | grep . >&2; then exit 1; fi
if cut -d' ' -f2 items | uniq -d | sed 's/^/error: two items have the hash /' | grep . >&2; then exit 1; fi
grep '^stub' items | cut -d' ' -f6- > stubs || :

step "module"
first="function_item (callee $main C.no_args)"
grep -E '^(code|stub) ' items | cut -d' ' -f6- | grep -vxF "$first" | sed 's/^function_item //' > callees || :
grep -E '^(data|constant|zeros|local) ' items | cut -d' ' -f6- > datums || :
term() {
  printf 'record { callees = (callee %s C.no_args) ∷ ' "$main"
  while read -r it; do printf '(%s) ∷ ' "$it"; done < callees
  printf '[]; datums = '
  while read -r it; do printf '(%s) ∷ ' "$it"; done < datums
  printf '[]; statics = '
  while read -r it; do printf '%s ∷ ' "$it"; done < statics
  printf '[] }'
}
{ echo "(callee $main C.no_args)"; sed 's/^/(/; s/$/)/' callees; } > callees_all
term | define Laid Layout
# In pieces, which print without nesting too deep.
echo 'bytes_in_pieces Whole Laid' | evaluate Bytes 'List (List ℕ)' Whole Laid
python3 "$here/tools/bytes.py" Bytes "$name.wasm"
# A function that this backend can't compile only overflows: its body calls the host's first function.
# Function 9 is the first own one, after the host's six and the three helpers, the first line of callees_all.
"$here/ext/wabt/wabt-1.0.42/bin/wasm2wat" "$name.wasm" |
  awk '/^  \(func \(;/ { f = $2; next } /^  \(/ { f = ""; next } f != "" { gsub(/ /, ""); body[f] = body[f] $0 } END { for (f in body) if (body[f] == "call0unreachable)") print f }' |
  tr -d '(;)' | sort -n | while read -r f; do sed -n "$((f - 8))p" callees_all; done > own_stubs
step "$(wc -c < "$name.wasm") bytes in $out/$name.wasm; $(wc -l < own_stubs) functions are stubs, listed in $out/own_stubs"
