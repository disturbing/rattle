// A Worker that runs a compiled Rattle program once for each request, with the request's body as
// standard input, and answers with its output and ending.
import program from './program.wasm';
import { run } from './host.mjs';

const base64 = (bytes) => btoa(String.fromCharCode(...bytes));

export default {
  async fetch(request) {
    const stdin = new Uint8Array(await request.arrayBuffer());
    const r = await run(program, { stdin });
    return Response.json({ outcome: r.outcome, stdout: base64(r.stdout), stderr: base64(r.stderr) });
  },
};
