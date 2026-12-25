#!/bin/bash
# wasm-check.sh logic|all WORK: checks the wasm32 backend's own AnTT project, which is in no Bazel package.
#
#   logic  antt checks its four libraries. This needs no compiler.
#   all    also compares the modules that rattle/build/rattle writes for a few programs with those of the AnTT backend,
#          and runs tests/unproved/wasm32.sh
#
# WORK is a new folder. It gets a log for each check, and report.json, as run-bazel.sh writes one. Like that, it passes
# if nothing failed but what .github/known-failures.json lists, with the step `wasm-check`.

set -euo pipefail
cd "$(dirname "$0")/../.."

mode=$1
mkdir -p "$2"
work=$(realpath "$2")
[ "$mode" = logic ] || [ "$mode" = all ] || { echo "usage: wasm-check.sh logic|all WORK" >&2; exit 2; }
wasm=rattle/compiler/backend/wasm results=()

# check TARGET COMMAND..: runs it, and keeps its status and what it printed.
check() {
  local target=$1 status=0 log
  log=$work/${target//\//_}.log
  shift
  echo "== $target"
  "$@" > "$log" 2>&1 || status=$?
  tail -n 40 "$log"
  results+=("$target" "$status" "$log")
}

# A failure here says nothing about the backend, so it ends the script without a report.
(cd antt && cargo build --locked --release --package antt)
antt=$PWD/antt/target/release/antt
# Not mounts/generate.sh, whose types.awk needs GNU awk. It writes the same.
python3 rattle/bootstrap/macos/generate_mounts.py

for library in model compiler processor backend; do
  check "$wasm/$library" env -C "$wasm/$library" "$antt" check --memory-limit 3GiB src
done

# The condition is there until the script is on main.
if [ "$mode" = all ] && [ -f "$wasm/tests/link_dump.sh" ]; then
  python3 rattle/bootstrap/macos/generate_sources.py "$antt"
  same_bytes() {
    "$wasm/tests/link_dump.sh" rattle/build/rattle rattle/build/seed/image "$work/dump" &&
      bash "$wasm/tests/all.sh" rattle/build/rattle "$work/dump" "$antt" "$work/programs" hello numbers fills float_ops
  }
  check "$wasm/tests" same_bytes
  check rattle/tests/unproved/wasm32.sh env RATTLE="$PWD/rattle/build/rattle" bash rattle/tests/unproved/wasm32.sh "$work/refusals"
fi

exec python3 -I .github/scripts/known_failures.py checks "$work/report.json" "${results[@]}"
