#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# self_build.sh SOURCES BUILD WORK: on Windows, in Git's bash, rattle.exe builds itself twice.
#   stage 1  BUILD/rattle.exe, which Linux built, compiles SOURCES and links WORK/1/rattle.exe
#   stage 2  WORK/1/rattle.exe does the same and links WORK/2/rattle.exe
# It fails unless both stages wrote the same bytes, in each object and in rattle.exe, and unless the objects and rattle.exe
# are also those that Linux made.
#
# SOURCES is what sources.sh wrote. BUILD holds rattle.exe and rattle_host.dll (bootstrap/windows.sh writes them). WORK must
# not exist yet. The steps are those of `optimize` in bootstrap/steps.sh, a dev build, and nothing is proved.
# Environment: JOBS, how many crates to compile at once (default: the number of processors). Each takes one thread.
# COMPILER and LINK, programs that take the place of both stages' rattle.exe, for compiling and for the link: for a test of
# this script where there is no Windows.
set -euo pipefail
[ $# = 3 ] || { echo "usage: self_build.sh SOURCES BUILD WORK" >&2; exit 2; }
export LC_ALL=C
[ ! -e "$3" ] || { echo "self_build.sh: $3 exists already" >&2; exit 2; }
sources=$(cd "$1" && pwd) build=$(cd "$2" && pwd)
mkdir -p "$3"
work=$(cd "$3" && pwd)
jobs=${JOBS:-$(nproc)}
libraries=core,os,access,heap,global,alloc,std
target=x86_64-windows

running=()
# Waits until fewer than $1 jobs run. A job that failed ends the script.
drain() {
  while [ ${#running[@]} -ge "$1" ] && [ ${#running[@]} -gt 0 ]; do
    wait "${running[0]}"
    running=("${running[@]:1}")
  done
}

# Takes the * from before each name in a list of sha256sum: Git's puts it there, and Linux's doesn't.
unmark() {
  sed 's|^\([0-9a-f]*\) [ *]|\1  |' "$@"
}

hashes() {
  sha256sum "$@" | unmark
}

# compile COMPILER OUT STEP CRATE ARGUMENT..
compile() {
  "$1" "$3" --threads 1 --library-crates "$libraries" --crate-name "$4" --output "$2/$4.$3" "${@:5}" 2> "$2/$4.$3.log" ||
    { echo "self_build.sh: $3 of $4 failed: $(cat "$2/$4.$3.log")" >&2; return 1; }
}

# stage COMPILER NAME
stage() {
  local out=../$2 crate root direct below dependency options inputs others=() object started=$SECONDS
  mkdir "$work/$2"
  # The roots are relative, as in the Linux build: a panic's message holds its file's path. So are the outputs, which keeps
  # the longest command (the link, with every object) far below the 32,767 characters that Windows allows.
  while IFS='|' read -r crate root direct below; do
    options=()
    for dependency in $direct; do
      options+=(--interface "$out/$dependency.interface" --codegen-interface "$out/$dependency.codegen-interface")
    done
    drain "$jobs"
    compile "$1" "$out" bodies "$crate" --target "$target" ${options[@]+"${options[@]}"} "$root" &
    running+=($!)
    compile "$1" "$out" interface "$crate" --target "$target" ${options[@]+"${options[@]}"} "$root"
    compile "$1" "$out" codegen-interface "$crate" --target "$target" ${options[@]+"${options[@]}"} "$root"
  done < "$sources/crates"
  drain 1
  echo "stage $2: bodies after $((SECONDS - started)) s"

  while IFS='|' read -r crate root direct below; do
    inputs=()
    for dependency in $below; do inputs+=("$out/$dependency.bodies"); done
    drain "$jobs"
    compile "$1" "$out" object "$crate" "$out/$crate.bodies" ${inputs[@]+"${inputs[@]}"} &
    running+=($!)
  done < "$sources/crates"
  drain 1
  echo "stage $2: objects after $((SECONDS - started)) s"

  for object in "$out"/*.object; do
    [ "$object" = "$out/rattle.object" ] || others+=("$object")
  done
  "${LINK:-$1}" link --unproved --target "$target" --library-crates "$libraries" --crate-name rattle \
    --image "$build/rattle_host.dll" --output "$out/rattle.exe" "$out/rattle.object" "${others[@]}"
  [ -s "$out/rattle.exe" ] || { echo "self_build.sh: stage $2 wrote no rattle.exe" >&2; exit 1; }
  # Windows looks for the DLL beside the program.
  cp "$build/rattle_host.dll" "$out/"
  (cd "$out" && hashes -- *.object rattle.exe) > "$work/$2.sha256"
  echo "stage $2: rattle.exe after $((SECONDS - started)) s, $(grep -c '\.object$' "$work/$2.sha256") objects"
}

# same WHAT A B: both lists name the same files with the same hashes.
same() {
  if diff <(sort -k 2 "$2") <(sort -k 2 "$3") > "$work/differences"; then
    echo "ok   $1"
  else
    echo "FAIL $1: $(grep -c '^[<>]' "$work/differences") lines differ" >&2
    head -20 "$work/differences" >&2
    failed=1
  fi
}

cp -r "$sources/tree" "$work/tree"
cd "$work/tree"
stage "${COMPILER:-$build/rattle.exe}" 1
stage "${COMPILER:-$work/1/rattle.exe}" 2

failed=0
{ unmark "$sources/objects.sha256"; (cd "$build" && hashes rattle.exe); } > "$work/linux.sha256"
same "stage 2 is stage 1, in each object and in rattle.exe" "$work/1.sha256" "$work/2.sha256"
same "stage 1 is what Linux made" "$work/linux.sha256" "$work/1.sha256"
grep ' rattle.exe$' "$work/2.sha256"
exit "$failed"
