// Copyright 2026 d-rattle contributors
// SPDX-License-Identifier: Apache-2.0
//
// The proof service on Cloudflare: one container, started by the first request with the right key. It sleeps after 15
// minutes without one. The container has no internet and no key of the bucket: its requests to http://store.internal end
// at `Store` here. There is one Durable Object, `one`, and it owns the container, so there is never a second.

import { DurableObject, WorkerEntrypoint } from "cloudflare:workers";

const IDLE = 15 * 60 * 1000;
const LARGEST = 32 * 1024 * 1024;
// What people ask. The calls of the workers in the container stay inside.
const PATHS = new Set(["/lacks", "/keep", "/prove", "/ends", "/state"]);

const say = (status, value) => Response.json(value, { status });
const pause = () => new Promise((done) => setTimeout(done, 300));
const digest = (text) => crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));

async function allowed(request, env) {
  const given = request.headers.get("Authorization") ?? "";
  // Without a key in the settings nobody gets in.
  if (!env.PROOF_KEY) return false;
  const [left, right] = await Promise.all([digest(given), digest(`Bearer ${env.PROOF_KEY}`)]);
  return crypto.subtle.timingSafeEqual(left, right);
}

export class Store extends WorkerEntrypoint {
  async fetch(request) {
    const name = new URL(request.url).pathname.slice(1);
    if (!/^(source|result)\/[0-9a-f]{64}$/.test(name)) return new Response(null, { status: 404 });
    const bucket = this.env.PROOFS;
    switch (request.method) {
      case "HEAD":
        return new Response(null, { status: (await bucket.head(name)) ? 200 : 404 });
      case "GET": {
        const found = await bucket.get(name);
        return found ? new Response(found.body) : new Response(null, { status: 404 });
      }
      case "PUT":
        await bucket.put(name, await request.arrayBuffer());
        return new Response(null, { status: 200 });
      case "DELETE":
        await bucket.delete(name);
        return new Response(null, { status: 204 });
      default:
        return new Response(null, { status: 405 });
    }
  }
}

export class Proofs extends DurableObject {
  // One start at a time, however many ask.
  up() {
    this.starting ??= this.start().finally(() => (this.starting = undefined));
    return this.starting;
  }

  async start() {
    const { container, storage } = this.ctx;
    // After a deploy or with a new key the old container goes. It gives its jobs back first, if it can.
    if (container.running && storage.kv.get("version") !== this.env.VERSION.id) {
      container.signal(15);
      for (let tries = 0; container.running && tries < 100; tries++) await pause();
      if (container.running) await container.destroy("replaced");
    }
    if (!container.running) {
      const { PROOF_KEY, PROOF_SIGNING_KEY } = this.env;
      await container.interceptOutboundHttp("store.internal", this.ctx.exports.Store({}));
      container.start({ image: container.images.base, instance: "standard-4", enableInternet: false, env: { PROOF_KEY, PROOF_SIGNING_KEY } });
      storage.kv.put("version", this.env.VERSION.id);
    }
    await container.setInactivityTimeout(IDLE);
    for (let tries = 0; tries < 100; tries++) {
      try {
        const answer = await container.getTcpPort(8080).fetch("http://container/health");
        await answer.arrayBuffer();
        if (answer.ok) return;
      } catch {
        // It doesn't listen yet.
      }
      await pause();
    }
    throw new Error(container.running ? "the container doesn't answer" : "the container stopped; see its log");
  }

  async fetch(request) {
    try {
      await this.up();
      const { pathname } = new URL(request.url);
      return await this.ctx.container.getTcpPort(8080).fetch(new Request(`http://container${pathname}`, request));
    } catch (error) {
      // prove.py asks again after a 503.
      return say(503, { error: `the service starts or restarts: ${error.message}` });
    }
  }
}

export default {
  async fetch(request, env) {
    const { pathname } = new URL(request.url);
    // It doesn't start the container, so nobody without a key can cause costs.
    if (pathname === "/health") return say(200, { ok: true });
    if (!(await allowed(request, env))) return say(401, { error: "unknown key" });
    if (!PATHS.has(pathname) || request.method !== "POST") return say(404, { error: "not here" });
    if (!(Number(request.headers.get("Content-Length") ?? NaN) <= LARGEST)) return say(413, { error: "too large, or without a length" });
    return env.CONTAINER.getByName("one").fetch(request);
  },
};
