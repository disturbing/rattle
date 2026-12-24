#!/bin/bash
# check.sh LIBRARY [FILE] [FLAGS...]: checks a library, or one file of it, with plain AnTT.
# Modified by d-rattle: Rattle is this tree, not a checkout beside it.
set -o pipefail
here=$(cd "$(dirname "$0")" && pwd)
export ANTT_CACHE_DIR=${ANTT_CACHE_DIR:-$here/.cache}
antt=${ANTT:-${RATTLE:-$here/../../..}/build/cargo/release/antt}
library=$1 file=${2:-src}; shift; shift
cd "$here/$library" && nice -n 15 timeout "${LIMIT:-100}" "$antt" check --memory-limit 3GiB "$@" "$file" 2>&1 |
  grep -v -e 'admitted (unchanged' -e ' 0 rejected, 0 with holes'
status=${PIPESTATUS[0]}
echo "exit $status"
exit "$status"
