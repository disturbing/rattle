#!/bin/bash
# compare.sh NAME: compares a program's runs, once tools/reference.sh and tools/wasm.sh have built it.
# Its output and its ending must be the same in the x86-64 executable, Rattle's interpreter and each
# runtime in RUNTIMES (by default node, wasmtime, workerd and chrome; see portable/runtimes.sh). A
# `main` that returns ends as an exit with its value, which is what Rattle's runtime does.
set -uo pipefail
here=$(cd "$(dirname "$(realpath "$0")")/.." && pwd)
name=$1 ref=$here/out/reference/$1 wasm=$here/out/wasm/$1
# A user's abort is `ud2` in x86-64, which Linux reports as SIGILL.
ending() { sed -n '1{s/^returned /exited /; s/^exited with status /exited /; s/^signal 4$/aborted/; s/^aborted: UserAbort$/aborted/; s/^panicked$/aborted/; p}' "$1"; }
x86=$(ending "$ref/x86.ending") interpreted=$(ending "$ref/interpret.ending")
[ -s "$wasm/$name.wasm" ] || { echo "$name: no module in $wasm"; exit 1; }
status=0 agreed=() checked="x86-64, the interpreter"
# The interpreter is a note, not a failure (it lacks some calls and runs out of steps on long runs),
# but it is named as agreeing only when it does.
if [ "$x86" != "$interpreted" ]; then
  echo "$name: note: x86-64 $x86, interpreter ${interpreted:-gave no ending}"; checked="x86-64"
elif ! cmp -s "$ref/x86.stdout" "$ref/interpret.stdout"; then
  echo "$name: note: x86-64 and the interpreter print differently"; checked="x86-64"
fi
for runtime in ${RUNTIMES:-node wasmtime workerd chrome}; do
  "$here/portable/runtimes.sh" "$runtime" "$wasm/$name.wasm" "$ref/stdin" "$wasm/$runtime"
  got=$(ending "$wasm/$runtime.ending")
  if [ "$got" != "$x86" ]; then echo "$name: $runtime $got, x86-64 $x86"; status=1
  elif ! cmp -s "$ref/x86.stdout" "$wasm/$runtime.stdout"; then
    echo "$name: $runtime prints differently from x86-64"; diff "$ref/x86.stdout" "$wasm/$runtime.stdout" | head -4; status=1
  else agreed+=("$runtime"); fi
done
[ $status = 1 ] || echo "$name: the same in $checked, ${agreed[*]} ($x86, $(wc -c < "$ref/x86.stdout") bytes of output)"
exit $status
