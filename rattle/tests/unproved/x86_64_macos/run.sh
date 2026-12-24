#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Builds the programs here for Intel Macs and runs them, on an Intel Mac or under Rosetta. It is run by hand, on a Mac:
#
#   RATTLE=/path/to/rattle LINK_MACOS=/path/to/link_macos tests/unproved/x86_64_macos/run.sh EMPTY_FOLDER
#
# Both programs have to be built from the same tree. `compile_graph` and `link_stage` of bootstrap/macos/build_rattle.py
# build `compiler/cli/link_macos` for the Mac that runs them. A `rattle` for Intel Macs links too, so it can be both.
# clang compiles c/calls.c.
set -euo pipefail

tests=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$1"
out=$(cd "$1" && pwd)
cd "$tests/../../.."
libraries=core,os,global,access,alloc,heap,std
options=(--target x86_64-macos --library-crates "$libraries")

# compile CRATE ROOT DEPENDENCY...
compile() {
    local crate=$1 root=$2 below=()
    for it in "${@:3}"; do
        below+=(--interface "$out/$it.rti" --codegen-interface "$out/$it.rtc")
    done
    "$RATTLE" interface "${options[@]}" --crate-name "$crate" ${below[@]+"${below[@]}"} \
        --codegen-output "$out/$crate.rtc" --output "$out/$crate.rti" "$root"
    "$RATTLE" object --baseline "${options[@]}" --crate-name "$crate" ${below[@]+"${below[@]}"} \
        --output "$out/$crate.object" "$root"
}

compile core library/core/src/lib.rt
compile os library/os/src/lib.rt core
compile global library/global/src/lib.rt core
compile access library/access/src/lib.rt core os
compile alloc library/alloc/src/lib.rt core global
compile heap library/heap/src/lib.rt core os access alloc
compile std library/std/src/lib.rt core os access heap global alloc

# link LINKER PROGRAM OPTION...
link() {
    local objects=()
    for it in core os global access alloc heap std "$2"; do objects+=("$out/$it.object"); done
    "$1" link --unproved "${options[@]}" --crate-name "$2" --output "$out/$2" "${@:3}" "${objects[@]}"
}

# ends PROGRAM CODE ARGUMENT...: runs the program, and checks its exit code.
ends() {
    local status=0
    printf "in\n" | RATTLE_X=héllo "$out/$1" "${@:3}" > "$out/printed" || status=$?
    [[ $status == "$2" ]] || { echo "$1 ended with $status, not $2"; exit 1; }
}

compile many tests/unproved/x86_64_macos/many.rt core os std
compile processes tests/unproved/x86_64_macos/processes.rt core std
compile calls tests/unproved/x86_64_macos/c/calls.rt core std
clang -arch x86_64 -O2 -Wall -Wextra -Werror -dynamiclib -o "$out/libcalls.dylib" tests/unproved/x86_64_macos/c/calls.c
link "$LINK_MACOS" many
link "$LINK_MACOS" processes
link "$LINK_MACOS" calls --image @loader_path/libcalls.dylib

mkdir "$out/empty"
cd "$out/empty"
ends many 7 a "b c" ""
diff "$out/printed" - <<'END'
args ["a", "b c", ""]
var Some("héllo")
arch x86_64 macos
deep 50000
floats 22.86601930182527
threads 320000 240000 320000
waited true
big 7
read Ok(3) "in\n"
map 332833500
made 0 -17
inside 0
full Err(Some(39))
moved Ok(()) Err(NotFound)
gone Ok(()) Ok(())
END
# SIGILL for a panic, and SIGTRAP for a full stack, as for the other systems.
ends many 132 panic
ends many 133 forever

ends processes 0
diff "$out/printed" - <<'END'
ended (700, true)
by itself (a, true)
stopped (137f, true)
goes on 0 (ffff, true)
runs 0
ended 0
by a true true true
none -10
unmapped 0
mapped Ok("012x456789")
refused -9
END

ends calls 42
diff "$out/printed" - <<'END'
sorted [1, 2, 3, 4] 7
passed 1 1 1
kept 1 1
small 20000 1050
thread 1209
threads true true
END

# The programs that check pointers of an `extern "C" fn` type on ARM64, against the same C half.
pointers=bootstrap/macos/tests/c_pointers
cd "$tests/../../.."
clang -arch x86_64 -O2 -Wall -Wextra -Werror -dynamiclib -o "$out/libabi.dylib" $pointers/abi.c
# passes NAME CODE PRINTED OPTION...
passes() {
    compile "$1" "$pointers/src/$1.rt" core os std
    link "$LINK_MACOS" "$1" "${@:4}"
    ends "$1" "$2"
    [[ $(< "$out/printed") == "$3" ]] || { echo "$1 printed something else:"; cat "$out/printed"; exit 1; }
}
passes dlsym 0 7
passes qsort 0 "1 2 3 4"
passes own 0 42
passes panic 132 ""
for it in main threads late; do passes $it 42 "" --image @loader_path/libabi.dylib; done
passes win64 5 ""

# Another program of the compiler refuses the link, and names this one.
if [[ $RATTLE != "$LINK_MACOS" ]]; then
    cp "$out/many.object" "$out/no.object"
    if link "$RATTLE" no 2> "$out/said"; then
        echo "rattle linked for Intel Macs"
        exit 1
    fi
    grep -qF "is done by the program" "$out/said"
    [[ ! -e $out/no ]]
fi
echo "x86_64-macos: ok"
