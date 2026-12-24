// Copyright 2026 d-rattle contributors
// SPDX-License-Identifier: Apache-2.0

// node tests/workerd.mjs WORKERD PROGRAM.wasm..: runs each program in workerd with `portable/channel.mjs`, and prints
// a line of JSON for each: its name, standard output and error, and its ending. Standard input is this script's own.
// The channel answers each framed call (u32 size, bytes) after a delay, with its letters turned to capitals and a
// reply in pieces of at most two bytes. workerd is only for tests: no user's build needs it.
import { spawn } from 'node:child_process';
import { copyFileSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { basename, dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const [workerd, ...programs] = process.argv.slice(2);
if (!workerd || programs.length === 0) throw new Error('usage: workerd.mjs WORKERD PROGRAM.wasm..');
const stdin = readFileSync(0);

const WORKER = `
import program from './program.wasm';
import { start } from './channel.mjs';

function answering() {
  let pending = [], reply = [];
  return {
    write(chunk) {
      pending.push(...chunk);
      if (pending.length < 4) return;
      const size = pending[0] | pending[1] << 8 | pending[2] << 16 | pending[3] << 24;
      if (pending.length < 4 + size) return;
      const text = new TextDecoder().decode(new Uint8Array(pending.splice(0, 4 + size)).subarray(4)).toUpperCase();
      reply.push(text.length, 0, 0, 0, ...new TextEncoder().encode(text));
    },
    async read(most) {
      await new Promise((resolve) => setTimeout(resolve, 5));
      return new Uint8Array(reply.splice(0, Math.min(most, 2)));
    },
  };
}

const base64 = (parts) => btoa(parts.map((part) => Array.from(part, (byte) => String.fromCharCode(byte)).join('')).join(''));

export default {
  async fetch(request) {
    const out = [], err = [];
    let ending;
    try {
      ending = 'exited ' + await start(program, {
        channel: answering(), stdin: new Uint8Array(await request.arrayBuffer()),
        stdout: (chunk) => out.push(chunk), stderr: (chunk) => err.push(chunk),
      });
    } catch (error) { ending = error.message; }
    return Response.json({ stdout: base64(out), stderr: base64(err), ending });
  },
};
`;

const freePort = () => new Promise((resolve, reject) => {
  const server = createServer().once('error', reject);
  server.listen(0, '127.0.0.1', () => { const { port } = server.address(); server.close(() => resolve(port)); });
});

async function runOne(program) {
  const folder = mkdtempSync(join(tmpdir(), 'rattle-workerd-')), port = await freePort();
  copyFileSync(program, join(folder, 'program.wasm'));
  copyFileSync(join(here, '..', 'portable', 'channel.mjs'), join(folder, 'channel.mjs'));
  writeFileSync(join(folder, 'worker.mjs'), WORKER);
  writeFileSync(join(folder, 'config.capnp'), `using Workerd = import "/workerd/workerd.capnp";
const config :Workerd.Config = (
  services = [(name = "main", worker = (
    modules = [
      (name = "worker.mjs", esModule = embed "worker.mjs"),
      (name = "channel.mjs", esModule = embed "channel.mjs"),
      (name = "program.wasm", wasm = embed "program.wasm")],
    compatibilityDate = "2025-05-01"))],
  sockets = [(name = "http", address = "127.0.0.1:${port}", http = (), service = "main")]);
`);
  let log = '', ended = false;
  const server = spawn(workerd, ['serve', join(folder, 'config.capnp')], { stdio: ['ignore', 'pipe', 'pipe'] });
  for (const stream of [server.stdout, server.stderr]) stream.on('data', (chunk) => { log += chunk; });
  const exited = new Promise((resolve) => { server.on('exit', () => { ended = true; resolve(); }); });
  try {
    for (let tries = 0; ; tries++) {
      try {
        const response = await fetch(`http://127.0.0.1:${port}/`, { method: 'POST', body: stdin, signal: AbortSignal.timeout(60000) });
        const text = await response.text();
        if (!response.ok) throw new Error(`${response.status} ${text}\n${log}`);
        const { stdout, stderr, ending } = JSON.parse(text);
        const decoded = (own) => Buffer.from(own, 'base64').toString();
        return { program: basename(program, '.wasm'), stdout: decoded(stdout), stderr: decoded(stderr), ending };
      } catch (error) {
        if (error.cause?.code !== 'ECONNREFUSED' || ended || tries === 200) throw new Error(`${error.message}\n${log}`);
        await new Promise((resolve) => setTimeout(resolve, 50));
      }
    }
  } finally {
    // On SIGTERM it may wait for connections that are kept open.
    server.kill('SIGKILL');
    if (!ended) await exited;
    rmSync(folder, { recursive: true });
  }
}

for (const program of programs) console.log(JSON.stringify(await runOne(program)));
