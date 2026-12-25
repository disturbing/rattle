#!/bin/bash
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0

# test_release.sh ARCHIVES WORK: installs the archive for x86-64 Linux from the folder ARCHIVES into a new HOME in the
# new folder WORK, and uses it as a user would. The checkout gives only the programs. Node runs the WebAssembly, and
# also workerd if WORKERD names one. WORK/arm64 keeps the programs that a machine with an ARM64 processor has to run.
set -euo pipefail

archives=$(realpath "$1")
rattle=$(cd "$(dirname "$0")/../.." && pwd)
mkdir "$2"
work=$(realpath "$2")
mkdir "$work"/{home,tmp,arm64}
cd "$work"
node=$(command -v node || true)

# clean COMMAND...: with no variable of the caller's, and nothing on PATH but the system's tools and the install.
clean() {
  env -i HOME="$work/home" TMPDIR="$work/tmp" PATH="$work/home/.local/bin:/usr/bin:/bin" "$@"
}
passed() {
  echo "ok: $*"
}
fail() {
  echo "FAILED: $*" >&2
  exit 1
}

[ "$(id -u)" != 0 ] || echo "note: this runs as root, so it doesn't show that the installer needs no root"
start=$(date +%s%N)
clean RATTLE_DOWNLOADS="file://$archives" sh "$archives/install.sh"
passed "installs in $((($(date +%s%N) - start) / 1000000)) ms"
folder=$(echo "$work"/home/.rattle/rattle-*)
lib=$folder/lib

# build TARGET NAME ROOT [OPTION]...
build() {
  clean rattle build --unproved --target "$1" --crate-name "$2" --output "$2" "${@:4}" \
    $(cat "$lib/$1/std.crates") "$2=$3,core,std" 2> notes || { cat notes; fail "build $2 for $1 ${*:4}"; }
}

cp "$rattle/tests/programs/hello/src/main.rt" hello.rt
cat > sums.rs << 'END'
//! Prints what depends on casts, floats, a map and the heap.
#![dialect(Rust)]
use std::collections::HashMap;

fn main() {
    let mut counts: HashMap<String, u32> = HashMap::new();
    for word in "one two three two three three".split(' ') {
        *counts.entry(String::from(word)).or_insert(0) += 1;
    }
    let mut all: Vec<(String, u32)> = counts.into_iter().collect();
    all.sort();
    for (word, count) in &all {
        println!("{word} {count}");
    }
    let mut total = 0u64;
    for i in 0i64..1000 {
        total = total.wrapping_mul(31).wrapping_add(((-3i64).wrapping_sub(i) as u32) as u64);
    }
    println!("{total} {}", (total % 1000) as f64 / 8.0);
}
END
python3 - > sums.expected << 'END'
total = 0
for i in range(1000):
    total = (total * 31 + ((-3 - i) & 0xffffffff)) % 2 ** 64
print("one 1\nthree 3\ntwo 2")
quotient = total % 1000 / 8
print(total, int(quotient) if quotient == int(quotient) else quotient)
END
echo hello > hello.expected

for level in "" --baseline -O3 "-O3 --whole-program"; do
  for program in hello.rt sums.rs; do
    name=${program%.*}
    start=$(date +%s%N)
    build x86_64-linux "$name" "$program" $level
    took=$((($(date +%s%N) - start) / 1000000))
    clean "./$name" > output || fail "$name $level ends with $?"
    diff output "$name.expected" || fail "$name $level prints something else"
    passed "x86_64-linux $name ${level:-dev}, built in $took ms"
  done
done

# The repository's own tests of casts, and of thousands of floats at -O3, with the library that is installed.
mkdir -p tree/tests/unproved tree/library/core
for file in "$lib"/x86_64-linux/core.rt*; do ln -s "$file" tree/library/core/; done
for test in casts many_floats; do
  cp "$rattle/tests/unproved/$test.sh" tree/tests/unproved/
  clean RATTLE="$folder/bin/rattle" bash "tree/tests/unproved/$test.sh" "$work/tmp/$test" || fail "$test.sh"
  passed "tests/unproved/$test.sh"
done

# Each proof starts with the logic, which has to be checked once.
logic=$(cat "$folder/logic.words")
mkdir checked
clean rattle logic --crate-name checked --output checked --threads "$(nproc)" $logic
passed "checks the logic"
proved=$rattle/bootstrap/macos/tests/proved_demo
prove() {
  clean rattle theorem --crate-name proved_demo --output proved_demo.theorem --checked-logic checked $logic \
    --antt "Lib.antt=$proved/proofs.antt" --untracked "$1"
}
prove "$proved/proved_demo.rt"
for level in "" -O3; do
  clean rattle verdict --crate-name proved_demo --output proved $level --checked-logic checked $logic proved_demo.theorem
  status=0
  clean ./proved || status=$?
  [ $status = 42 ] || fail "the proved program ${level:-dev} ends with $status"
  passed "proves a program and its machine code, ${level:-dev}"
done
sed 's/\b42\b/43/' "$proved/proved_demo.rt" > false.rt
! cmp -s "$proved/proved_demo.rt" false.rt || fail "false.rt is no other program"
if prove "$work/false.rt" > notes 2>&1; then fail "a false claim got a theorem"; fi
grep -q "doesn't prove\|goal" notes || { cat notes; fail "a false claim is refused for another reason"; }
passed "refuses a false claim"

# WebAssembly, outside any checkout. Its library comes from the installed files, or from the installed sources.
if [ "$node" ]; then
  cat > floats.rs << 'END'
fn main() {
    let x = std::hint::black_box(0.5f64);
    println!("{:.6} {:.6} {:.6} {:.6} {}", x.sin(), x.cos(), x.atan2(2.0), x.sqrt(), (x * 5.0).round());
}
END
  python3 -c 'from math import *; print("%.6f %.6f %.6f %.6f 3" % (sin(0.5), cos(0.5), atan2(0.5, 2), sqrt(0.5)))' > floats.expected
  sources=$(printf '%s ' core=src os=src,core access=src,core,os global=src,core alloc=src,core,global \
    heap=src,core,os,access,alloc std=src,core,os,access,heap,global,alloc |
    sed -E "s#([a-z]+)=src#\1=$folder/library/\1/src/lib.rt#g")
  for level in "" -O3; do
    for program in hello.rt sums.rs floats.rs; do
      name=${program%.*}
      for from in files sources; do
        words=$(cat "$lib/wasm32/std.crates")
        [ $from = files ] || words="--library-crates core,os,access,global,alloc,heap,std $sources"
        start=$(date +%s%N)
        clean rattle build --unproved --target wasm32 $level --crate-name "$name" --output "$name.$from.wasm" \
          $words "$name=$program,core,std" 2> notes || { cat notes; fail "wasm32 $name ${level:-dev} from the $from"; }
        took=$((($(date +%s%N) - start) / 1000000))
        "$node" "$folder/wasm/run.mjs" "$name.$from.wasm" < /dev/null > output 2> ending || { cat ending; fail "Node"; }
        diff output "$name.expected" || fail "wasm32 $name ${level:-dev} prints something else in Node"
        passed "wasm32 $name ${level:-dev} from the $from: $(stat -c %s "$name.$from.wasm") bytes in $took ms, in Node"
      done
      cmp "$name.files.wasm" "$name.sources.wasm" || echo "note: the two modules of $name ${level:-dev} differ"
      sha256sum "$name.files.wasm" | tee -a wasm.sums
      [ "${WORKERD:-}" ] || continue
      ln -sfn "$rattle/compiler/backend/wasm/portable" portable
      WORKERD=$WORKERD bash portable/runtimes.sh workerd "$name.files.wasm" /dev/null in-workerd
      diff in-workerd.stdout "$name.expected" || { cat in-workerd.*; fail "wasm32 $name in workerd"; }
      passed "wasm32 $name ${level:-dev} in workerd"
    done
  done
fi

if [ "$node" ]; then
  # A module whose host calls its function has a library of its own.
  cat > module.rs << 'END'
#[unsafe(no_mangle)]
pub extern "C" fn sum(count: u32) -> u64 {
    let mut all: Vec<u64> = Vec::new();
    for i in 0..count { all.push(i as u64 * 3); }
    all.iter().sum()
}
END
  for level in "" -O3; do
    clean rattle build --unproved --target wasm32 --wasm-library --wasm-memory 1048576 $level --crate-name module \
      --output module.wasm $(cat "$lib/wasm32-library/std.crates") module=module.rs,core,std 2> notes || { cat notes; fail "a library module"; }
    [ "$("$node" -e '
      const wasm = require("fs").readFileSync("module.wasm");
      WebAssembly.instantiate(wasm, { rattle: { panic() { throw new Error("panic"); } } })
        .then(({ instance }) => console.log(String(instance.exports.sum(1000))));')" = 1498500 ] || fail "a library module's sum"
    passed "wasm32 library module ${level:-dev}, called from Node"
  done

  # Its many builds are compared with fresh ones, and the library comes from the installed sources.
  mkdir serve
  clean RATTLE_LIBRARY="$folder/library" THREADS="$(nproc)" python3 "$rattle/compiler/backend/wasm/tests/serve.py" \
    "$folder/bin/rattle" "$work/serve" || fail "rattle build --serve"
  passed "rattle build --serve"
fi

python3 "$rattle/bootstrap/macos/check_frames.py" "$work/home/.local/bin/rattle"
passed "keeps saved registers apart in ARM64 programs"
for level in "" -O3; do
  for program in hello.rt sums.rs; do
    name=${program%.*}
    build aarch64-linux "$name" "$program" $level
    mv "$name" "arm64/$name${level:--dev}"
    cp "$name.expected" arm64/
  done
done
passed "all of it. A machine with an ARM64 processor still has to run WORK/arm64"
