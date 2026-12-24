#!/bin/bash
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0

# all.sh RATTLE DUMP ANTT WORK [PROGRAM...]: tests the wasm32 backend on the programs of tests/wasm (or on those named).
#
# For each program, without -O3 and with it:
# - `rattle build --unproved --target wasm32` and DUMP (tests/dump) have to write the same module, except for
#   `plain_casts`: its exact casts are those of a proof, which `rattle build --unproved` makes none of;
# - the AnTT backend has to compute the same bytes and find the same layout (compare.py --survey);
#   The survey asks the bootstrap's x86 backend what a function names. That one refuses the casts of each program named `*casts`,
#   so only their bytes are compared, with our layout: the theorem holds for each.
# - in Node, the module has to print what the interpreter prints for the same MIR, and end the same way.
#   `clocks` and `channel` are left out of that: the interpreter has no such calls. workerd.mjs runs `channel`.
#
# WORK is a new folder. It needs Python, awk and Node, which only these tests do: no build of a user's needs them.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
rattle=$(realpath "$1") dump=$(realpath "$2") antt=$(realpath "$3")
mkdir "$4"
cd "$4"
shift 4
export RATTLE_CACHE=$PWD/kept
export ANTT_CACHE_DIR=${ANTT_CACHE_DIR:-$PWD/cache}
library=$here/../../../../library
crates=(core os access heap global alloc std)
names=$(IFS=,; echo "${crates[*]}")
if [[ $# == 0 ]]; then
    set -- $(ls "$here/wasm")
fi

python3 "$here/proof_list.py"
bash "$here/calls.sh"

used=() bodies=() mir=() listed=()
below=
# step STEP CRATE ENDING ROOT: with the casts of `rattle build`, but in `plain_casts` with those that a proof is about.
# The target is the one whose files `build --target wasm32` reads.
step() {
    local casts=(--lossy-casts "$2")
    [[ $2 != plain_casts ]] || casts=()
    "$rattle" "$1" --target x86_64-linux --library-crates "$names" --crate-name "$2" --output "$2.$3" \
        ${casts[@]+"${casts[@]}"} ${used[@]+"${used[@]}"} "$4"
}
for crate in "${crates[@]}"; do
    root=$library/$crate/src/lib.rt
    step interface "$crate" interface "$root"
    step codegen-interface "$crate" rtc "$root"
    step bodies "$crate" bodies "$root"
    step mir "$crate" mir "$root"
    used+=(--interface "$crate.interface" --codegen-interface "$crate.rtc")
    bodies+=("$crate.bodies") mir+=("$crate.mir") listed+=("$crate=$root$below")
    below+=",$crate"
done

failed=0
fail() { echo "FAILED: $*"; failed=1; }

for program; do
    root=$here/wasm/$program/main.rt
    step bodies "$program" bodies "$root"
    step mir "$program" mir "$root"
    for path in plain checked; do
        level=()
        [[ $path == plain ]] || level=(-O3)
        at=$program.$path
        read -r main depth < <("$dump" "$program" "$at" "$path" "${bodies[@]}" "$program.bodies")
        "$rattle" build --unproved --target wasm32 ${level[@]+"${level[@]}"} --library-crates "$names" \
            --crate-name "$program" --output "$at.built" "${listed[@]}" "$program=$root$below" 2> "$at.notes" ||
            { cat "$at.notes"; fail "$at: build"; continue; }
        [[ $program == plain_casts ]] || cmp "$at.built" "$at.wasm" || fail "$at: the build's module isn't the dump's"
        survey=(--survey)
        [[ $program != *casts ]] || survey=()
        python3 "$here/compare.py" ${survey[@]+"${survey[@]}"} --path "$path" --main "$main" --depth "$depth" \
            "$antt" "$at.terms" "$at.layout" "$at.wasm" "$at.work" > "$at.compared" 2>&1 || fail "$at: compare.py"
        echo "$at: $(paste -sd' ' "$at.compared")"
        [[ $program != clocks && $program != channel ]] || continue

        "$rattle" interpret --crate-name "$program" --output "$at.end" "${mir[@]}" "$program.mir" \
            > "$at.expected" 2> /dev/null < /dev/null || :
        node "$here/../portable/run.mjs" "$at.wasm" > "$at.out" 2> "$at.err" < /dev/null || :
        cmp "$at.out" "$at.expected" || fail "$at: other output than the interpreter's"
        case $(head -1 "$at.end") in
        "returned 0") ending="exited 0" ;;
        "exited with status "*) ending="exited $(sed -n '1s/exited with status //p' "$at.end")" ;;
        aborted*) ending=panicked ;;
        *) ending="an ending that this script knows" ;;
        esac
        [[ $(tail -1 "$at.err") == "$ending" ]] ||
            fail "$at: ended with '$(tail -1 "$at.err")', the interpreter with '$(head -1 "$at.end")'"
    done
done
exit $failed
