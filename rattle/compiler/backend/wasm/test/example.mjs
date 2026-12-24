// Runs the compiled MIR of compiler/src/Example.antt in Node and in the model, and compares them.
import { execFileSync } from 'node:child_process';
import { homedir } from 'node:os';

const root = new URL('..', import.meta.url).pathname;
const antt = process.env.ANTT ?? `${homedir()}/Code/ext/rattle/rattle/build/cargo/release/antt`;
const printed = execFileSync(antt, ['nf', '--whole', '--memory-limit', '3GiB', 'src/Example.antt', 'results'], {
  cwd: `${root}compiler`, encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'],
  env: { ...process.env, ANTT_CACHE_DIR: `${root}.cache` } });
const [[valid, ...bytes], ...seen] = [...printed.matchAll(/\((\d[\d\s∷]*)∷ \[\]\)/g)].map((m) => m[1].match(/\d+/g).map(BigInt));
if (process.env.EXAMPLE_OUT) (await import('node:fs')).writeFileSync(process.env.EXAMPLE_OUT, new Uint8Array(bytes.map(Number)));
if (valid !== 1n) throw new Error('the model calls the module invalid');
const calls = [[0n, 64n], [1n, 64n], [10n, 128n], [100n, 65528n]];
if (seen.length !== calls.length) throw new Error(printed.slice(0, 500));
calls.forEach(([count, at], i) => {
  const e = new WebAssembly.Instance(new WebAssembly.Module(new Uint8Array(bytes.map(Number)))).exports;
  const sum = BigInt.asUintN(64, e.f0(count, at));
  const engine = [0n, 1n, sum, new DataView(e.m.buffer).getBigUint64(Number(at), true)].join(' ');
  const wanted = (3n * count * (count - 1n)) / 2n;
  const same = engine === seen[i].join(' ') && sum === wanted;
  console.log(`count ${count}: engine ${engine}; model ${seen[i].join(' ')}; ${same ? 'same' : 'DIFFERENT'}`);
  if (!same) process.exitCode = 1;
});
console.log(`${bytes.length} bytes of WebAssembly`);
