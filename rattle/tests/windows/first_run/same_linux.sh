#!/usr/bin/env bash
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0

# same_linux.sh BEFORE AFTER OUT: do two compilers make the same of this tree for x86-64 Linux? Each compiles the crates of stage 1
# (compiler/cli/bootstrap) with --baseline, and links them. Every file has to have the same bytes, but for the compiler's own source
# hash in its header. It needs the generated files of steps.sh's `generate_sources`. It doesn't compare -O3.
set -euo pipefail
[ $# = 3 ] || { echo "usage: same_linux.sh BEFORE AFTER OUT" >&2; exit 2; }
here=$(realpath "$(dirname "$0")")
# shellcheck disable=SC2034  # The loop below reads both by their names.
before=$(realpath "$1") after=$(realpath "$2") out=$(realpath -m "$3")
[ ! -e "$out" ] || { echo "same_linux.sh: $out exists" >&2; exit 1; }
mkdir -p "$out"/{before,after}
cd "$here/../../.."
# shellcheck source=/dev/null
source bootstrap/steps.sh
export ANTT_CACHE_DIR=$out/antt-cache
for one in before after; do
  echo "$one: $(sha256sum "${!one}")"
  compile "${!one}" "$out/$one" compiler/cli/bootstrap > /dev/null
  link "${!one}" "$out/$one" bootstrap
done
python3 -I "$here/same.py" "$out/before" "$out/after"
