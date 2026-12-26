#!/bin/bash
# keep-checker.sh PUBLISHED: puts the published proof checker into rattle/build, if this tree's has the same sources.
#
# `toolchain.py fetch` has put a release into the folder PUBLISHED. It fails if that release's checker has other sources,
# or if it has none, and then rattle/bootstrap/steps.sh has to build one (build_checker).
#
# A compiler with another optimizer would build other bytes from the same sources. Every proof's name in Bazel's cache
# has the hash of those bytes, so a second build of the checker would have everything proved again for nothing.

set -euo pipefail
published=$(realpath "$1")
cd "$(dirname "$0")/../.."

theirs=$(python3 -I -c 'import json, sys; print(json.load(open(sys.argv[1])).get("checker_key", ""))' "$published/manifest.json")
ours=$(python3 -I .github/scripts/toolchain.py checker-key)
if [ "$ours" != "$theirs" ]; then
  echo "Proof checker: its sources have changed, so it is built"
  exit 1
fi
mkdir -p rattle/build
install "$published/rattle-checker" rattle/build/rattle-checker
echo "Proof checker: as published"
