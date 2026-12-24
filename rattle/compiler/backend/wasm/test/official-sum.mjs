// Adds up the lines that official.mjs printed into the given files.
import { readFileSync } from 'node:fs';
const sum = { files: 0, 'files with something run': 0, passed: 0, failed: 0, kinds: {}, skipped: {} }, broken = [], failures = [], slow = [];
const add = (to, from) => { for (const k in from) to[k] = (to[k] ?? 0) + from[k]; };
for (const f of process.argv.slice(2)) for (const line of readFileSync(f, 'utf8').trim().split('\n')) {
  let r; try { r = JSON.parse(line); } catch { r = { name: f, broken: line.slice(0, 200) }; }
  sum.files++;
  if (r.broken) { broken.push(`${r.name}: ${r.broken.slice(0, 260)}`); continue; }
  if (r.passed) sum['files with something run']++;
  sum.passed += r.passed; sum.failed += r.failures.length; add(sum.kinds, r.kinds); add(sum.skipped, r.skipped); failures.push(...r.failures);
}
sum.skipped = Object.fromEntries(Object.entries(sum.skipped).sort((a, b) => b[1] - a[1]));
console.log(JSON.stringify(sum, null, 1)); console.log(`${broken.length} broken\n${broken.join('\n')}`); console.log(failures.slice(0, 40).join('\n'));
