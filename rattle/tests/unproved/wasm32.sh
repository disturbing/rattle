#!/bin/bash
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Checks what `--target wasm32` refuses, that a refused build leaves no file, and that the library's units which a build
# keeps for the next change nothing. The form of these checks is that of
# refusals.sh and targets.sh. Running the modules is up to compiler/backend/wasm/tests.
set -euo pipefail

rattle=$(realpath "$RATTLE")
library=$(realpath "$(dirname "$0")/../../library")
mkdir -p "$1"
cd "$1"
export RATTLE_CACHE=$PWD/kept

names=core,os,access,heap,global,alloc,std
listed=()
below=
for name in core os access heap global alloc std; do
    listed+=("$name=$library/$name/src/lib.rt$below")
    below+=",$name"
done

# build ARGUMENT...: builds app.rt.
build() {
    rm -f app.wasm
    "$rattle" build --target wasm32 --library-crates $names --crate-name app --output app.wasm "$@" \
        "${listed[@]}" "app=app.rt$below" 2> errors
}

# refuses MESSAGE ARGUMENT...
refuses() {
    if build "${@:2}" || ! grep -qF -e "$1" errors || [[ -e app.wasm ]]; then
        echo "a build with ${*:2} should say: $1"
        cat errors
        exit 1
    fi
}

echo 'fn main() { }' > app.rt
refuses 'needs `--unproved`'
for level in "" --baseline -O3; do
    build --unproved $level
    [[ $(head -c 8 app.wasm | od -An -tx1 | tr -d ' \n') == 0061736d01000000 ]]
    grep -q 'no theorem covers' errors
done

# It has no use for these.
for option in "--image x.dylib" "--stack-size 1048576" "--fuel 3"; do
    # shellcheck disable=SC2086
    refuses "doesn't take \`${option%% *}\`" --unproved $option
done
refuses 'is only supported on ARM64' --unproved --cpu armv8.0-a

# The names go after the module, which stays as it is, and no other target takes them.
build --unproved
mv app.wasm plain.wasm
build --unproved --wasm-names
size=$(wc -c < plain.wasm)
[[ $(wc -c < app.wasm) -gt $size ]]
cmp <(head -c $((size)) app.wasm) plain.wasm
grep -qF 'app::main' app.wasm
if "$rattle" build --unproved --wasm-names --crate-name app --output app.elf app.rt 2> errors ||
    ! grep -qF 'only `--target wasm32` takes `--wasm-names`' errors; then
    echo 'another target should refuse --wasm-names'
    cat errors
    exit 1
fi

# No step about proofs or other code takes the target.
for step in logic contracts theorem typing verdict object export; do
    if "$rattle" $step --target wasm32 --crate-name app --output app.$step app.rt 2> errors ||
        ! grep -qF 'only `build --unproved` writes code for it' errors || [[ -e app.$step ]]; then
        echo "$step should refuse the target"
        cat errors
        exit 1
    fi
done

# There are no threads, and a program that may start one is told so, not made to fail as it runs.
cat > app.rt << 'END'
#[unconfined]
fn main() {
    std::thread::spawn(|| ()).join();
}
END
refuses 'has no threads' --unproved

# A file for this target stands in for the usual one, and only here.
mkdir -p twin
echo 'mod which; fn main() -> u8 { which::NUMBER }' > twin/main.rt
echo 'pub const NUMBER: u8 = 1;' > twin/which.rt
echo 'pub const NUMBER: u8 = 2 + this_is_not_there;' > twin/which.wasm32.rt
"$rattle" interface --crate-name twin --output twin.interface --library-crates core,std twin/main.rt 2> errors || :
if grep -q 'this_is_not_there' errors; then echo 'which.wasm32.rt was read for another target'; exit 1; fi
if "$rattle" interface --target wasm32 --crate-name twin --output twin.interface twin/main.rt 2> errors ||
    ! grep -q 'this_is_not_there' errors; then
    echo 'which.wasm32.rt should stand in for which.rt'
    cat errors
    exit 1
fi

# A function that the backend can't compile is an error if `main` reaches it.
cat > app.rt << 'END'
#[unconfined]
fn main() {
    println!("{}", std::hint::black_box(3u128) as f64);
}
END
refuses "can't compile yet" --unproved

# So is one that calls a generic method of a `dyn`, whose table is made as the program runs.
cat > app.rt << 'END'
#![dialect(Rust)]
trait Shows {
    fn show<T: std::fmt::Display>(&self, it: T) -> String;
}
impl Shows for u8 {
    fn show<T: std::fmt::Display>(&self, it: T) -> String {
        format!("{self} {it}")
    }
}
fn main() {
    let it: Box<dyn Shows> = std::hint::black_box(Box::new(1u8));
    println!("{}", it.show(5u64));
}
END
refuses "can't compile yet" --unproved

# So is one that makes a `dyn` of a type whose layout isn't worked out, since it has too many parts: 70,000 here, and
# 65,536 are the most. The type's table would say that its size is 0.
too_wide() {
    awk 'BEGIN {
        for (i = 0; i < 200; i++) {
            printf "struct G%d(", i
            for (j = 1; j <= 350; j++) printf "[(); %d], ", i * 350 + j
            print ");"
        }
        printf "struct Wide("
        for (i = 0; i < 200; i++) printf "G%d, ", i
        print "[u8; 1000]);"
    }'
    echo 'trait Shows { fn number(&self) -> u64; }'
    echo 'impl Shows for Wide { fn number(&self) -> u64 { 7 } }'
}
{
    echo '#![dialect(Rust)]'
    too_wide
    cat << 'END'
fn show(at: *const u8) -> u64 {
    let it: &dyn Shows = unsafe { &*(at as *const Wide) };
    it.number()
}
fn main() {
    let bytes = [0u8; 1000];
    println!("{}", show(std::hint::black_box(bytes.as_ptr())));
}
END
} > app.rt
refuses "can't compile yet:" --unproved
grep -qx '  app::show' errors || { echo 'the error should name the function'; cat errors; exit 1; }
refuses 'whose layout this compiler' --unproved -O3

# With that table, freeing such a box did nothing, so a library module ran out of memory here.
{
    echo '#![dialect(Rust)]'
    too_wide
    cat << 'END'
#[unsafe(no_mangle)]
pub extern "C" fn rounds(count: u64) -> u64 {
    let mut sum = 0;
    for _ in 0..count {
        let at = Box::into_raw(Box::new([0u8; 1000]));
        let it: Box<dyn Shows> = unsafe { Box::from_raw(at as *mut Wide) };
        sum += it.number();
    }
    sum
}
END
} > app.rt
refuses "can't compile yet:" --unproved --wasm-library
grep -qx '  app::rounds' errors || { echo 'the error should name the function'; cat errors; exit 1; }

# ---- A build that runs again gives the module that a fresh one does, after each edit

cat > app.rt << 'END'
#[unconfined]
fn main() {
    println!("one");
}
END
cp app.rt original.rt
mkfifo asks answers
"$rattle" build --unproved --incremental --target wasm32 --library-crates $names --crate-name app \
    --output again.wasm "${listed[@]}" "app=app.rt$below" < asks > answers 2> again.errors &
session=$!
exec 7> asks 8< answers
# answers WORD: what the session says of the build that it has just done.
answers() {
    read -r answer <&8
    if [[ $answer != "$1" ]]; then
        echo "the session should say $1, not $answer"
        cat again.errors
        exit 1
    fi
}
answers ok
for edit in 's/one/two/' 's/one/a longer line/' 's/println/let it = vec![1u8, 2]; println/; s/"one"/"{}", it.len()/' 's/println.*/missing();/' ''; do
    sed "$edit" original.rt > app.rt
    echo >&7
    if build --unproved; then
        answers ok
        cmp again.wasm app.wasm
    else
        answers failed
        [[ ! -e again.wasm ]]
    fi
done
exec 7>&-
wait $session
grep -q 'nothing named `missing` is in scope' again.errors

# ---- The library's kept units

rm -r kept

echo 'fn main() { }' > app.rt
RATTLE_CACHE='' build --unproved
mv app.wasm expected.wasm
# same WHAT: a build gives the module that one without kept units does, and leaves one whole entry.
same() {
    build --unproved
    if ! cmp app.wasm expected.wasm || [[ $(find kept -name sums | wc -l) -ne ${2:-1} ]] ||
        [[ $(find kept -mindepth 1 -maxdepth 1 | wc -l) -ne ${2:-1} ]]; then
        echo "$1: another module, or a stray entry"
        find kept
        exit 1
    fi
}
same 'an entry that is there'
entry=$(dirname "$(find kept -name sums)")
printf '\377' | dd of="$entry/std.rtb" bs=1 seek=100000 conv=notrunc 2> /dev/null
same 'an entry with a damaged file'
rm "$entry/core.rti"
same 'an entry that lacks a file'
: > "$entry/sums"
same 'an entry with no hashes'
rm -r "$entry"
"$rattle" build --unproved --target wasm32 --library-crates $names --crate-name app --output other.wasm \
    "${listed[@]}" "app=app.rt$below" 2> /dev/null &
build --unproved
wait $!
cmp other.wasm expected.wasm
same 'after two builds at once'

# A change to the library leads to another entry, and so does a change back to the first.
cp -RL "$library" copy
chmod -R u+w copy
for name in core os access heap global alloc std; do
    listed=("${listed[@]/#$name=$library/$name=copy}")
done
RATTLE_CACHE='' build --unproved
mv app.wasm expected.wasm
same 'the library in another folder' 2
echo '// Changed.' >> copy/global/src/lib.rt
same 'a changed library' 3
: > copy/std/src/unused.rt
same 'a library with one more file' 4

# With nowhere to keep them, the build goes on.
RATTLE_CACHE=$PWD/app.rt/none build --unproved
cmp app.wasm expected.wasm

# ---- A library module, whose host calls the crate's exports

listed=()
below=
for name in core os access heap global alloc std; do
    listed+=("$name=$library/$name/src/lib.rt$below")
    below+=",$name"
done
cat > app.rt << 'END'
#![dialect(Rust)]
#[unsafe(no_mangle)]
pub extern "C" fn step(state: &mut [u64], input: &[u64]) {
    state[0] += input[0];
}
END
refuses 'must be defined in the crate' --unproved
for option in "--wasm-frame 64" "--wasm-memory 65536" --wasm-canonical-nans; do
    # shellcheck disable=SC2086
    refuses 'need `--wasm-library`' --unproved $option
done
RATTLE_CACHE='' build --unproved --wasm-library --wasm-frame 64
mv app.wasm expected.wasm

# The library's units are kept for it too. No later build changes them, whatever its options, so each takes them.
rm -r kept
build --unproved --wasm-library --wasm-frame 64
cmp app.wasm expected.wasm
[[ $(find kept -name sums | wc -l) -eq 1 ]]
# But for `used`, whose time each build sets: a listing shows minutes, so with it this fails when one ends in between.
state() { find kept -type f ! -name used -exec ls -li {} + | sort; }
state > before
for options in "--wasm-frame 64" --wasm-names \
    "-O3 --wasm-frame 4096 --stack-size 16384 --wasm-memory 131072 --wasm-canonical-nans"; do
    # shellcheck disable=SC2086
    build --unproved --wasm-library $options
    if ! cmp <(state) before; then
        echo "a library module with $options should take the kept units"
        exit 1
    fi
done
# A folder that stays the same could also be one that nothing reads. A build repairs what it reads.
rm "$(find kept -name std.rtb)"
build --unproved --wasm-library --wasm-frame 64
cmp app.wasm expected.wasm
[[ $(find kept -name std.rtb | wc -l) -eq 1 ]]
# A program's library has other files, so it is another entry.
echo 'fn main() { }' > app.rt
build --unproved
[[ $(find kept -name sums | wc -l) -eq 2 ]]
