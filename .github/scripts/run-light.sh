#!/bin/bash
# run-light.sh TITLE QUERY FOLDER: runs the tests that a query of affected.py names with rattle/build/rattle, and writes
# FOLDER/events.json and what run-bazel.sh puts beside it.

set -euo pipefail
title=$1 query=$2 folder=$3
scripts=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$folder"
"$scripts/list-tests.sh" "$query" > "$folder/targets"
echo "$(wc -l < "$folder/targets") tests"
if [ -s "$folder/targets" ]; then
  "$scripts/run-bazel.sh" "$title" "$folder/events.json" --define checked=off --target_pattern_file="$folder/targets"
fi
