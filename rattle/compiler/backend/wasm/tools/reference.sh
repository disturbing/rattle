#!/bin/bash
# reference.sh NAME FILE: builds a one-file program with Rattle's own x86-64 backend, unproved, and
# runs it and Rattle's MIR interpreter on standard input. In out/reference/NAME: the executable, and
# each one's output and ending (`x86.*` and `interpret.*`).
set -euo pipefail
here=$(cd "$(dirname "$(realpath "$0")")/.." && pwd)
R=${RATTLE:-$(cd "$here/.." && pwd)/ext/rattle/rattle}
name=$1 file=$(realpath "$2") out=$here/out/reference/$1
crates=core,os,access,heap,global,alloc,std
mkdir -p "$out"
cat > "$out/stdin"
libraries=$(for c in ${crates//,/ }; do echo "$c=$here/ext/lib/$c/$c.rti"; done)
"$R/build/rattle" build --unproved --target x86_64-linux --crate-name "$name" --output "$out/$name" --library-crates $crates \
  $libraries "$name=$file,core,std"
"$R/build/rattle" mir --target x86_64-linux --crate-name "$name" --output "$out/$name.rtm" --library-crates $crates \
  $(for c in core std; do echo "--interface $here/ext/lib/$c/$c.rti"; done) "$file"
set +e
"$out/$name" < "$out/stdin" > "$out/x86.stdout" 2> "$out/x86.stderr"
status=$?
set -e
if [ "$status" -ge 128 ]; then echo "signal $((status - 128))"; else echo "exited $status"; fi > "$out/x86.ending"
"$R/build/rattle" interpret --crate-name "$name" --output "$out/interpret.ending" \
  "$here"/ext/mir/{core,os,access,heap,global,alloc,std}.rtm "$out/$name.rtm" \
  < "$out/stdin" > "$out/interpret.stdout" 2> "$out/interpret.stderr" || :
