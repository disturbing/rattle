#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Checks the Windows part of `std` (`os/windows.rt` and the files below it):
#  * for Linux, std's interface, codegen interface and object are the same as with those files and `os.windows.rt`
#    deleted, so a Linux program or proof cannot see them;
#  * `os.windows.rt` is `os.rt` and one more line;
#  * the twins of the system calls (`os/linux.windows.rt`, `os/linux/unproved.windows.rt`, `intrinsics.windows.rt`) are
#    what `std_windows/seam/gen.py` writes from `os/linux.rt`, `os/linux/unproved.rt` and `intrinsics.rt`, and are those
#    files but for the bodies of the calls;
#  * a part of `std::os::windows` that defines a call is bound by regenerating the twins, and a part whose function has
#    another signature than the call's is refused;
#  * for `--target x86_64-windows`, std compiles, and a program that uses `std::os::windows` compiles against it,
#    while for Linux the same program does not;
#  * `wide.rt` and `error.rt`, which are plain code, run here, in a program that has them as modules.
set -euo pipefail

rattle=$(realpath -s "$RATTLE")
here=$(realpath -s "$(dirname "$0")")
library=$here/../../library
work=$1
mkdir -p "$work"
cd "$work"

crates=(core global os access heap alloc std)
list=$(IFS=,; echo "${crates[*]}")
declare -A below=([core]="" [global]="core" [os]="core" [access]="core os" [heap]="core access os" [alloc]="core global" \
    [std]="core access alloc global heap os")

# step STEP CRATE ROOT OUTPUT [OPTION...]. The interfaces below a crate are in $work/below.
step() {
    local options=() dependency
    for dependency in ${below[$2]}; do
        options+=(--interface "$work/below/$dependency.interface" --codegen-interface "$work/below/$dependency.codegen-interface")
    done
    "$rattle" "$1" --library-crates "$list" --crate-name "$2" --output "$4" "${@:5}" "${options[@]}" "$3"
}

# The crates below std, once. Nothing of them is read differently for Windows.
mkdir -p below
for crate in "${crates[@]}"; do
    [[ $crate == std ]] && break
    step interface "$crate" "$library/$crate/src/lib.rt" "below/$crate.interface"
    step codegen-interface "$crate" "$library/$crate/src/lib.rt" "below/$crate.codegen-interface"
    step object "$crate" "$library/$crate/src/lib.rt" "below/$crate.object" --baseline
done

# Two copies of std. The files are read in a folder of the same name, so that each output holds the same paths.
rm -rf full pruned
for copy in full pruned; do
    mkdir -p "$copy/std"
    cp -rL "$library/std/src" "$copy/std/src"
done
rm -rf pruned/std/src/os/windows pruned/std/src/os/windows.rt pruned/std/src/os.windows.rt pruned/std/src/os/linux.windows.rt \
    pruned/std/src/os/linux/unproved.windows.rt pruned/std/src/intrinsics.windows.rt
[[ -e full/std/src/os/windows.rt && -e full/std/src/os.windows.rt && -e full/std/src/os/linux.windows.rt && \
    -e full/std/src/os/linux/unproved.windows.rt && -e full/std/src/intrinsics.windows.rt ]] || { echo "std has no Windows files"; exit 1; }

# std() COPY NAME [OPTION...] builds std from COPY, and writes the files NAME.interface, NAME.codegen-interface and NAME.object.
std() {
    (
        cd "$1"
        for output in interface codegen-interface object; do
            local extra=()
            [[ $output == object ]] && extra=(--baseline)
            step "$output" std std/src/lib.rt "$work/$2.$output" "${extra[@]}" "${@:3}"
        done
    )
}

std full full.linux
std pruned pruned.linux
std full full.explicit --target x86_64-linux
std full full.windows --target x86_64-windows

# Linux does not see the Windows files.
for output in interface codegen-interface object; do
    cmp full.linux.$output pruned.linux.$output || { echo "the Windows files change std's $output for Linux"; exit 1; }
    cmp full.linux.$output full.explicit.$output || { echo "--target x86_64-linux changes std's $output"; exit 1; }
done
# Windows reads them.
for output in interface codegen-interface object; do
    if cmp -s full.linux.$output full.windows.$output; then echo "the Windows target read the same files as Linux (std's $output)"; exit 1; fi
done
grep -aq ProcessPrng full.windows.object || { echo "std for Windows does not hold the Windows imports"; exit 1; }
! grep -aq ProcessPrng full.linux.object || { echo "std for Linux holds a Windows import"; exit 1; }

# The twins of the system calls are what the generator writes, and their original with bodies for the calls.
seam=$here/std_windows/seam
python3 "$seam/gen.py" --check "$library/std/src" || { echo "regenerate the twins: python3 $seam/gen.py $library/std/src"; exit 1; }

# A part that defines a call is bound to it, and the twin that is written compiles. A part with another signature is refused.
rm -rf bound
mkdir -p bound/std
cp -rL "$library/std/src" bound/std/src
cp "$here/std_windows/seam/getpid.rt" bound/std/src/os/windows/env.rt
sed -i 's/^pub mod error;/pub mod env;\npub mod error;/' bound/std/src/os/windows.rt
python3 "$seam/gen.py" bound/std/src > /dev/null
grep -q 'crate::os::windows::env::getpid()' bound/std/src/os/linux.windows.rt || { echo "the call getpid is not bound to env::getpid"; exit 1; }
python3 "$seam/gen.py" --check bound/std/src > /dev/null
(cd bound && step interface std std/src/lib.rt "$work/bound.interface" --target x86_64-windows) ||
    { echo "std with a bound call does not compile for Windows"; exit 1; }
sed -i 's/pub unsafe fn getpid() -> isize/pub unsafe fn getpid(extra: u32) -> isize/' bound/std/src/os/windows/env.rt
if python3 "$seam/gen.py" bound/std/src > bound.log 2>&1; then echo "gen.py accepted getpid with another signature"; exit 1; fi
grep -q 'env::getpid does not have the signature' bound.log || { echo "gen.py refused for another reason"; cat bound.log; exit 1; }

# os.windows.rt is os.rt and `pub mod windows;`, as the Windows target reads them (comments left out).
code() { grep -v '^//' "$1"; }
diff <(code "$library/std/src/os.rt" | sed '/^pub mod unix;$/a pub mod windows;') <(code "$library/std/src/os.windows.rt") ||
    { echo "os.windows.rt is not os.rt with the line \`pub mod windows;\` after \`pub mod unix;\`"; exit 1; }

# A program that uses the helpers of the Windows part: it compiles for Windows and not for Linux.
deps=()
for crate in "${crates[@]}"; do
    [[ $crate == std ]] || deps+=(--interface "$work/below/$crate.interface" --codegen-interface "$work/below/$crate.codegen-interface")
done
# app NAME FOLDER ROOT [OPTION...] compiles ROOT in FOLDER against the std that std() wrote as full.NAME.
app() {
    (
        cd "$2"
        "$rattle" object --baseline --library-crates "$list" --crate-name app --output "$work/app.$1" "${@:4}" "${deps[@]}" \
            --interface "$work/full.$1.interface" --codegen-interface "$work/full.$1.codegen-interface" "$3"
    )
}
mkdir -p program
cp "$here/std_windows/uses.rt" program/app.rt
app windows program app.rt --target x86_64-windows
if app linux program app.rt 2> errors; then
    echo "a Linux program can use std::os::windows"
    exit 1
fi
grep -q 'windows' errors || { echo "the error for a Linux program that uses std::os::windows does not name it"; cat errors; exit 1; }

# `wide.rt` and `error.rt` are plain code that does not need Windows, so they run here, as modules of a program.
rm -rf helpers
cp -r "$here/std_windows/helpers" helpers
mkdir -p helpers/os/windows
cp "$library/std/src/os/windows/wide.rt" "$library/std/src/os/windows/error.rt" helpers/os/windows/
app linux helpers main.rt
objects=()
for crate in "${crates[@]}"; do
    [[ $crate == std ]] && objects+=(full.linux.object) || objects+=("below/$crate.object")
done
"$rattle" link --unproved --library-crates "$list" --crate-name app --output helpers.exe app.linux "${objects[@]}"
chmod +x helpers.exe
status=0
./helpers.exe || status=$?
[[ $status == 0 ]] || { echo "helpers.exe exits with $status, the number of the check that failed"; exit 1; }
echo "std: Linux is unchanged, Windows compiles, the helpers run"
