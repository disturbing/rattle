#!/bin/bash
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Checks that `build` puts no absolute path into a program: the same sources in two folders give the same bytes, and
# those have neither folder's name. Without that, a program would say which user built it.
set -euo pipefail

rattle=$(realpath "$RATTLE")
library=$(realpath "$(dirname "$0")/../../library")
mkdir -p "$1"
cd "$1"
work=$(pwd -P)

names=core,os,access,heap,global,alloc,std
# make FOLDER: a library, a crate below the program and the program.
make() {
    mkdir -p "$1/project/src" "$1/shared/low/src"
    cp -RL "$library" "$1/library"
    chmod -R u+w "$1/library"
    cat > "$1/shared/low/src/lib.rt" << 'END'
#![dialect(Rust)]
mod inner;
pub fn check(x: u64) -> u64 { inner::check(x) }
END
    cat > "$1/shared/low/src/inner.rt" << 'END'
#![dialect(Rust)]
pub fn check(x: u64) -> u64 {
    if x == 7 { panic!("seven") }
    x + file!().len() as u64
}
END
    cat > "$1/project/src/main.rt" << 'END'
#![dialect(Rust)]
fn main() {
    let x = std::hint::black_box(6u64);
    println!("{} {}", file!(), low::check(x));
    let all = [1u8, 2, 3];
    println!("{}", all[low::check(x) as usize]);
}
END
}

# listed FOLDER PROGRAM: the crates, with absolute roots but for the program's, which is PROGRAM.
listed() {
    local below='' name
    for name in core os access heap global alloc std; do
        echo "$name=$1/library/$name/src/lib.rt$below"
        below+=",$name"
    done
    echo "low=$1/shared/low/src/lib.rt$below"
    echo "app=$2$below,low"
}

# build FOLDER PROGRAM OUTPUT OPTION...: from the folder of the program.
build() {
    local crates
    crates=$(listed "$1" "$2")
    # shellcheck disable=SC2086
    (cd "$1/project" && RATTLE_CACHE=$work/$(basename "$1").kept "$rattle" build --unproved --library-crates $names --crate-name app \
        --output "$work/$3" "${@:4}" $crates 2> "$work/errors") || { cat errors; exit 1; }
}

fail() { echo "$1"; exit 1; }

first=$work/first
second=$work/another-folder
make "$first"
make "$second"
for options in '--target x86_64-linux' '--target x86_64-linux --baseline' '--target x86_64-linux -O3 --whole-program' \
    '--target arm64-macos' '--target aarch64-linux -O3 --whole-program' '--target wasm32' '--target wasm32 -O3'; do
    # shellcheck disable=SC2086
    {
        build "$first" "$first/project/src/main.rt" one $options
        build "$second" "$second/project/src/main.rt" two $options
        build "$first" src/main.rt three $options
    }
    cmp one two || fail "$options: the folder is in the program"
    cmp one three || fail "$options: the program's root as an absolute path gives another program"
    for output in one three; do
        ! grep -aqF -e "$work" -e "$HOME/" $output || fail "$options: $output has an absolute path"
        for path in low/inner.rt src/main.rt; do
            grep -aqF "$path" $output || fail "$options: $output lacks $path"
        done
    done
done

# A build that runs again gives the same, before an edit and after.
for target in x86_64-linux wasm32; do
    for folder in "$first" "$second"; do
        rm -f asks answers
        mkfifo asks answers
        # shellcheck disable=SC2046
        (cd "$folder/project" && RATTLE_CACHE='' exec "$rattle" build --unproved --incremental --target $target \
            --library-crates $names --crate-name app --output "$work/$(basename "$folder").again" \
            $(listed "$folder" "$folder/project/src/main.rt")) < asks > answers 2> errors &
        exec 7> asks 8< answers
        read -r answer <&8
        [[ $answer == ok ]] || { cat errors; fail "$target: the session failed"; }
        cp "$folder/project/src/main.rt" original.rt
        sed 's/6u64/5u64/' original.rt > "$folder/project/src/main.rt"
        echo >&7
        read -r answer <&8
        [[ $answer == ok ]] || { cat errors; fail "$target: the session failed after an edit"; }
        exec 7>&-
        wait $!
        cp original.rt "$folder/project/src/main.rt"
        ! grep -aqF -e "$work" -e "$HOME/" "$(basename "$folder").again" || fail "$target: a session's program has an absolute path"
    done
    cmp first.again another-folder.again || fail "$target: the folder is in a session's program"
done

# The compiler's own messages keep the real path.
echo 'fn main() { missing(); }' > "$first/project/src/main.rt"
crates=$(listed "$first" "$first/project/src/main.rt")
# shellcheck disable=SC2086
if "$rattle" build --unproved --library-crates $names --crate-name app --output one $crates 2> errors ||
    ! grep -qF "$first/project/src/main.rt" errors; then
    cat errors
    fail 'an error should have the real path'
fi
