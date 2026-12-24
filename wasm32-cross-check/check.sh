#!/bin/bash
# check.sh NAME COMMAND...: compares what a program prints with expected.txt, line by line.
name=$1; shift
"$@" < /dev/null 2> "$name.err" | tr -d '\r' > "$name.txt"
tail -n 1 "$name.err"
if cmp "$name.txt" expected.txt; then
  echo "$name: all $(wc -l < expected.txt | tr -d ' ') lines are the same"
else
  diff "$name.txt" expected.txt || true
  exit 1
fi
