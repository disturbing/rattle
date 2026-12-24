#!/bin/bash
# differential.sh JOBS MODULES: runs JOBS processes of differential.mjs, each on its own seeds, and
# adds up what they say.
cd "$(dirname "$0")/.." && mkdir -p out
# Each process needs up to about 0.7 GiB, and 6 GiB should stay free for others.
free=$(awk '/MemAvailable/ { print int($2 / 1048576) }' /proc/meminfo)
if ((free < 6 + $1)); then echo "only $free GiB of memory is available, too little for $1 processes"; exit 1; fi
rm -f out/part*.json
for ((j = 0; j < $1; j++)); do
  nice -n 15 node test/differential.mjs $((1000 + j * $2)) "$2" >"out/part$j.json" 2>"out/part$j.err" &
done
wait
node -e '
const parts = process.argv.slice(1).map((f) => require("fs").readFileSync(f, "utf8").trim());
const sum = { calls: 0, failures: 0, broken: 0, valid: 0, invalid: 0, endings: {}, used: {} };
const add = (to, from) => { for (const k in from) to[k] = (to[k] ?? 0) + from[k]; };
for (const p of parts) {
  const line = p.split("\n").at(-1);
  if (!line.startsWith("{")) { sum.broken++; continue; }
  if (p.includes("\n")) console.log(p.slice(0, 600));
  const r = JSON.parse(line);
  sum.calls += r.calls; sum.failures += r.failures; sum.valid += r.valid; sum.invalid += r.invalid; add(sum.endings, r.endings); add(sum.used, r.used);
}
sum.kinds = Object.keys(sum.used).length;
sum.rarest = Object.entries(sum.used).sort((a, b) => a[1] - b[1]).slice(0, 6);
delete sum.used;
console.log(JSON.stringify(sum, null, 1));' out/part*.json
