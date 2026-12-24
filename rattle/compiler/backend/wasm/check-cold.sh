#!/bin/bash
# check-cold.sh: checks both libraries and everything they use without the cache, and says how long
# Modified by d-rattle: Rattle is this tree, not a checkout beside it.
# it takes and how much memory. No axioms are allowed, since none is named.
cd "$(dirname "$0")" && mkdir -p out
antt=${ANTT:-${RATTLE:-$(cd ../../.. && pwd)}/build/cargo/release/antt}
for library in model compiler processor; do
  start=$(date +%s.%N)
  (cd $library && nice -n 15 timeout 300 python3 -c '
import resource, subprocess, sys
code = subprocess.call(sys.argv[1:])
u = resource.getrusage(resource.RUSAGE_CHILDREN)
print("cpu %.1f s, peak memory %.2f GiB" % (u.ru_utime + u.ru_stime, u.ru_maxrss / 2**20))
sys.exit(code)' "$antt" check --no-cache --memory-limit 3GiB src) >out/cold-$library 2>&1
  echo "$library: exit $?, $(echo "$(date +%s.%N) - $start" | bc | cut -c1-5) s, $(tail -1 out/cold-$library)"
  grep -a "with errors\|axiom\|hole" out/cold-$library | cut -c1-200
done
