// Added by d-rattle.
// node test/zeroed.mjs [WORKERD]: checks in Node, and in workerd if its path is given, that the memory
// which `portable/host.mjs` gives a program is zero under the statics when the program starts, but for the
// module's data. The backend leaves long runs of zeros out of the data (`Program.pieces_of`), and the
// model says that a new memory is zero (`Wasm.Observed.initial`), so a program relies on this.
//
// The module here has two pieces of data. Its entry writes the first page from the image to standard
// output, then fills it with ones. It runs twice in each runtime, so a memory that is used again shows.
import { spawn } from 'node:child_process';
import { copyFileSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { run } from '../portable/host.mjs';

const image = 65536 + 1024 * 1024, page = 65536;
const pieces = [[5, [1, 2, 3]], [60000, [4]]];

const leb = (n) => { // signed, which is also right for the small unsigned numbers here
  const bytes = [];
  for (;;) {
    const low = n & 127;
    n >>= 7;
    if ((n === 0 && !(low & 64)) || (n === -1 && low & 64)) return [...bytes, low];
    bytes.push(low | 128);
  }
};
const size = (n) => { const bytes = []; do { bytes.push(n & 127 | (n > 127 ? 128 : 0)); n >>= 7; } while (n); return bytes; };
const list = (items) => [...size(items.length), ...items.flat()];
const text = (s) => list([...Buffer.from(s)]);
const section = (id, bytes) => [id, ...size(bytes.length), ...bytes];
const i32 = (n) => [0x41, ...leb(n)], i64 = (n) => [0x42, ...leb(n)];
const code = [
  0, // no locals
  ...i64(1), ...i64(1), ...i64(image), ...i64(page), ...i64(0), ...i64(0), ...i64(0), 0x10, 0, 0x1a, // write
  ...i32(image), ...i32(255), ...i32(page), 0xfc, 11, 0, // memory.fill
  0x0b,
];
const program = new Uint8Array([
  0, 0x61, 0x73, 0x6d, 1, 0, 0, 0,
  ...section(1, list([[0x60, ...list(Array(7).fill([0x7e])), ...list([[0x7e]])], [0x60, 0, 0]])),
  ...section(2, list([
    [...text('host'), ...text('2'), 0, 0],
    [...text('host'), ...text('m'), 2, 1, ...size(image / page + 1), ...size(65536)],
  ])),
  ...section(3, list([[1]])),
  ...section(7, list([[...text('m'), 2, 0], [...text('f0'), 0, 1]])),
  ...section(10, list([list(code.map((byte) => [byte]))])),
  ...section(11, list(pieces.map(([at, bytes]) => [0, ...i32(image + at), 0x0b, ...list(bytes.map((byte) => [byte]))]))),
]);

const wanted = new Uint8Array(page);
for (const [at, bytes] of pieces) wanted.set(bytes, at);

let bad = false;
function check(name, outcome, found) {
  const at = found.length === page ? found.findIndex((byte, i) => byte !== wanted[i]) : 0;
  const good = outcome === 'returned from the entry' && found.length === page && at === -1;
  console.log(`${name}: ${good ? 'zero but for the data' : `WRONG: ${outcome}, ${found.length} bytes, first wrong at ${at}`}`);
  bad ||= !good;
}

async function inNode() {
  const module = new WebAssembly.Module(program);
  for (const time of [1, 2]) {
    const fromBytes = await run(program);
    check(`node, from bytes, run ${time}`, fromBytes.outcome, fromBytes.stdout);
    const fromModule = await run(module);
    check(`node, from a module, run ${time}`, fromModule.outcome, fromModule.stdout);
  }
}

const freePort = () => new Promise((resolve, reject) => {
  const server = createServer().once('error', reject);
  server.listen(0, '127.0.0.1', () => { const { port } = server.address(); server.close(() => resolve(port)); });
});

async function inWorkerd(workerd) {
  const folder = mkdtempSync(join(tmpdir(), 'zeroed-')), port = await freePort();
  for (const name of ['program-worker.mjs', 'host.mjs']) {
    copyFileSync(fileURLToPath(new URL(`../portable/${name}`, import.meta.url)), join(folder, name));
  }
  writeFileSync(join(folder, 'program.wasm'), program);
  writeFileSync(join(folder, 'config.capnp'), `using Workerd = import "/workerd/workerd.capnp";
const config :Workerd.Config = (
  services = [(name = "main", worker = (
    modules = [
      (name = "worker.mjs", esModule = embed "program-worker.mjs"),
      (name = "host.mjs", esModule = embed "host.mjs"),
      (name = "program.wasm", wasm = embed "program.wasm")],
    compatibilityDate = "2025-06-01"))],
  sockets = [(name = "http", address = "127.0.0.1:${port}", http = (), service = "main")]);
`);
  const server = spawn(workerd, ['serve', join(folder, 'config.capnp')], { stdio: ['ignore', 'inherit', 'inherit'] });
  let failed = null;
  server.once('error', (error) => { failed = error; });
  server.once('exit', (status) => { failed ??= new Error(`workerd ended with ${status}`); });
  try {
    const ask = () => fetch(`http://127.0.0.1:${port}/`, { method: 'POST', body: '' });
    let answer;
    for (let tries = 0; !answer; tries++) {
      if (failed) throw failed;
      try { answer = await ask(); } catch (error) {
        if (tries === 150) throw error;
        await new Promise((resolve) => setTimeout(resolve, 200));
      }
    }
    for (const time of [1, 2]) {
      const { outcome, stdout } = await answer.json();
      check(`workerd, run ${time}`, outcome, new Uint8Array(Buffer.from(stdout, 'base64')));
      if (time === 1) answer = await ask();
    }
  } finally {
    server.kill();
    rmSync(folder, { recursive: true });
  }
}

await inNode();
if (process.argv[2]) await inWorkerd(process.argv[2]);
else console.log('workerd: not run, as no path was given');
process.exit(bad ? 1 : 0);
