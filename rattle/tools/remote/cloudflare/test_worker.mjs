// Copyright 2026 d-rattle contributors
// SPDX-License-Identifier: Apache-2.0
//
// node --test test_worker.mjs: the Worker with stand-ins for the container and the bucket. It needs Node 22.15 or newer.

import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";

const BASE = "export class DurableObject { constructor(ctx, env) { this.ctx = ctx; this.env = env; } } export const WorkerEntrypoint = DurableObject;";
registerHooks({
  resolve: (name, context, next) =>
    name === "cloudflare:workers" ? { url: `data:text/javascript,${encodeURIComponent(BASE)}`, shortCircuit: true } : next(name, context),
});
crypto.subtle.timingSafeEqual = (left, right) => Buffer.from(left).equals(Buffer.from(right));
const { default: worker, Proofs, Store } = await import("./worker.js");

const KEY = "k".repeat(64);
const HASH = "a".repeat(64);

function service({ slow = 0, stubborn = false } = {}) {
  const seen = { starts: [], asked: [], intercepted: [], signals: [], idle: 0 };
  const kept = new Map();
  const container = {
    running: false,
    images: { base: "the image" },
    signal: (number) => {
      seen.signals.push(number);
      if (!stubborn) container.running = false;
    },
    destroy: async () => void (container.running = false),
    interceptOutboundHttp: async (host, to) => void seen.intercepted.push([host, to, container.running]),
    start: (options) => {
      assert.equal(container.running, false);
      container.running = true;
      seen.starts.push(options);
    },
    setInactivityTimeout: async (time) => void (seen.idle = time),
    getTcpPort: (port) => ({
      fetch: async (url) => {
        const request = new Request(url);
        if (slow-- > 0) throw new Error("not yet");
        seen.asked.push([port, request.method, new URL(request.url).pathname, await request.text(), request.headers.get("Authorization")]);
        return Response.json({ ok: true });
      },
    }),
  };
  const env = { PROOF_KEY: KEY, PROOF_SIGNING_KEY: "s".repeat(64), OTHER: "no", VERSION: { id: "1" } };
  const one = new Proofs({ container, storage: { kv: { get: (name) => kept.get(name), put: (name, value) => void kept.set(name, value) } }, exports: { Store: () => "the store" } }, env);
  env.CONTAINER = { getByName: (name) => (assert.equal(name, "one"), one) };
  const ask = (path, { method = "POST", key = `Bearer ${KEY}`, body = "{}", ...more } = {}) => {
    const headers = { ...(key && { Authorization: key }), "Content-Length": String(body.length), ...more.headers };
    return worker.fetch(new Request(`https://x.example${path}`, { method, headers, ...(method === "POST" && { body }) }), env);
  };
  return { seen, container, env, ask };
}

test("only the right key gets in, and nothing else starts the container", async () => {
  const { ask, seen, env } = service();
  for (const key of [null, "", KEY, "Bearer ", "Bearer x", `Bearer ${KEY}x`]) assert.equal((await ask("/state", { key })).status, 401);
  assert.equal((await ask("/health", { method: "GET", key: null })).status, 200);
  for (const path of ["/take", "/finish", "/files", "/beat", "/", "/state/x"]) assert.equal((await ask(path)).status, 404);
  assert.equal((await ask("/state", { method: "GET" })).status, 404);
  assert.equal((await ask("/keep", { headers: { "Content-Length": "99999999" } })).status, 413);
  delete env.PROOF_KEY;
  for (const key of ["Bearer undefined", "Bearer ", null]) assert.equal((await ask("/state", { key })).status, 401);
  assert.equal(seen.starts.length, 0);
});

test("many requests start it once, without internet, and get through", async () => {
  const { ask, seen, container } = service({ slow: 2 });
  const answers = await Promise.all(Array.from({ length: 5 }, () => ask("/prove", { body: '{"specs":[]}' })));
  assert.deepEqual(answers.map((it) => it.status), [200, 200, 200, 200, 200]);
  assert.deepEqual(seen.starts, [{ image: "the image", instance: "standard-4", enableInternet: false, env: { PROOF_KEY: KEY, PROOF_SIGNING_KEY: "s".repeat(64) } }]);
  assert.deepEqual(seen.intercepted, [["store.internal", "the store", false]]);
  assert.equal(seen.idle, 900000);
  assert.deepEqual(seen.asked.at(-1), [8080, "POST", "/prove", '{"specs":[]}', `Bearer ${KEY}`]);
  container.running = false;
  assert.equal((await ask("/state")).status, 200);
  assert.equal(seen.starts.length, 2);
});

test("after a deploy the old container is told to stop, and a new one starts", async () => {
  for (const stubborn of [false, true]) {
    const { ask, seen, env } = service({ stubborn });
    await ask("/state");
    await ask("/state");
    assert.deepEqual([seen.starts.length, seen.signals], [1, []]);
    env.VERSION.id = "2";
    assert.equal((await ask("/state")).status, 200);
    assert.deepEqual([seen.starts.length, seen.signals], [2, [15]]);
    await ask("/state");
    assert.equal(seen.starts.length, 2);
  }
});

test("a container that doesn't come up is a 503, which prove.py tries again", async () => {
  const { ask, container } = service();
  container.interceptOutboundHttp = async () => {
    throw new Error("no room");
  };
  const answer = await ask("/state");
  assert.equal(answer.status, 503);
  assert.match((await answer.json()).error, /no room/);
});

test("the store takes sources and results, and nothing else", async () => {
  const kept = new Map();
  const bucket = {
    head: async (name) => (kept.has(name) ? {} : null),
    get: async (name) => (kept.has(name) ? { body: kept.get(name) } : null),
    put: async (name, data) => void kept.set(name, new Uint8Array(data)),
    delete: async (name) => void kept.delete(name),
  };
  const store = new Store({}, { PROOFS: bucket });
  const ask = (method, name, body) => store.fetch(new Request(`http://store.internal/${name}`, { method, body }));
  assert.equal((await ask("HEAD", `source/${HASH}`)).status, 404);
  assert.equal((await ask("PUT", `source/${HASH}`, "text")).status, 200);
  assert.equal((await ask("HEAD", `source/${HASH}`)).status, 200);
  assert.equal(await (await ask("GET", `source/${HASH}`)).text(), "text");
  assert.equal((await ask("DELETE", `source/${HASH}`)).status, 204);
  assert.equal((await ask("GET", `source/${HASH}`)).status, 404);
  for (const name of ["", "source/", `other/${HASH}`, `source/${HASH}x`, `source/${HASH.toUpperCase()}`]) assert.equal((await ask("PUT", name, "x")).status, 404);
  assert.equal((await ask("POST", `source/${HASH}`, "x")).status, 405);
  assert.equal(kept.size, 0);
});
