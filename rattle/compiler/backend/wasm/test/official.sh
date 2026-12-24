#!/bin/bash
# official.sh JOBS: runs the official test suite in the model, JOBS files at a time, and adds up the
# answers. A process needs up to about 1 GiB. memory_copy and memory_fill take the longest.
cd "$(dirname "$0")/.." || exit 1
rm -rf out/suite && mkdir -p out/suite
{ echo memory_copy; echo memory_fill; ls ext/testsuite/*.wast | xargs -n1 basename -s .wast | grep -vx 'memory_copy\|memory_fill'; } |
  LIMIT=${LIMIT:-600} xargs -P "$1" -I{} sh -c 'nice -n 15 node test/official.mjs {} >out/suite/{}.json 2>&1'
node test/official-sum.mjs out/suite/*.json
