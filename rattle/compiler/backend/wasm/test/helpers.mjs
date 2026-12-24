// node test/helpers.mjs PROGRAM.wasm [CALLS]: calls the backend's three helpers (functions 6, 7 and 8, exported as f0, f1 and f2)
// of a compiled program with random numbers and compares each answer with BigInt arithmetic.
import fs from 'node:fs';

const [file, callsArg] = process.argv.slice(2);
const calls = Number(callsArg ?? 20000);
const memory = new WebAssembly.Memory({ initial: 256, maximum: 65536 });
const stop = () => { throw new Error('the host was called'); };
const host = { m: memory, 0: stop, 1: stop, 2: stop, 3: stop, 4: stop, 5: stop };
const { exports } = new WebAssembly.Instance(new WebAssembly.Module(fs.readFileSync(file)), { host });
const [mulh, divide, compare] = [exports.f0, exports.f1, exports.f2];
if (!mulh || !divide || !compare) throw new Error('the helpers are not exported as f0, f1 and f2');

const W = 1n << 64n;
const u = (x) => BigInt.asUintN(64, x);
// Mostly edge-like numbers, with plenty of small and large ones.
const edges = [0n, 1n, 2n, 3n, 255n, 256n, (1n << 32n) - 1n, 1n << 32n, (1n << 63n) - 1n, 1n << 63n, W - 2n, W - 1n];
const word = () => {
  const r = Math.random();
  if (r < 0.3) return edges[Math.floor(Math.random() * edges.length)];
  let x = 0n;
  for (let i = 0; i < 4; i++) x = (x << 16n) | BigInt(Math.floor(Math.random() * 65536));
  return r < 0.6 ? x >> BigInt(Math.floor(Math.random() * 64)) : x;
};

let failures = 0;
const check = (what, got, want) => {
  if (got !== want) { failures++; if (failures <= 10) console.log(`${what}: got ${got}, want ${want}`); }
};
for (let i = 0; i < calls; i++) {
  const [a, b, c, d] = [word(), word(), word(), Math.random() < 0.5 ? 0n : word()];
  check(`mulh ${a} ${b}`, u(mulh(a, b)), (a * b) / W);
  const n = a + W * b, dd = c + W * d;
  const q = dd === 0n ? 0n : n / dd, r = dd === 0n ? n : n % dd;
  for (let kind = 0n; kind < 4n; kind++) {
    const want = [q % W, q / W, r % W, r / W][Number(kind)];
    check(`divide ${a} ${b} ${c} ${d} ${kind}`, u(divide(a, b, c, d, kind)), want);
  }
}
const bytes = new Uint8Array(memory.buffer);
for (let i = 0; i < calls / 10; i++) {
  const count = Math.floor(Math.random() * 20), left = 1000 + Math.floor(Math.random() * 1000), right = 3000;
  for (let j = 0; j < count; j++) bytes[left + j] = bytes[right + j] = Math.floor(Math.random() * 4);
  if (count > 0 && Math.random() < 0.7) bytes[right + Math.floor(Math.random() * count)] = Math.floor(Math.random() * 4);
  let want = 0n;
  for (let j = 0; j < count; j++) {
    if (bytes[left + j] < bytes[right + j]) { want = W - 1n; break; }
    if (bytes[left + j] > bytes[right + j]) { want = 1n; break; }
  }
  check(`compare ${left} ${right} ${count}`, u(compare(BigInt(left), BigInt(right), BigInt(count))), want);
}
console.log(failures === 0 ? `helpers: ${calls} products, ${4 * calls} divisions and ${calls / 10} comparisons agree` : `helpers: ${failures} answers differ`);
process.exit(failures === 0 ? 0 : 1);
