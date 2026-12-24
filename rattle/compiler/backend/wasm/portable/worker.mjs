import { probe } from './probe.mjs';
import example from './example.wasm';
export default {
  fetch(request, env) {
    const e = new WebAssembly.Instance(example).exports;
    const at = 128n, sum = String(e.f0(10n, at));
    let bare;
    try { new WebAssembly.Module(new Uint8Array([0, 0x61, 0x73, 0x6d, 1, 0, 0, 0])); bare = 'allowed'; } catch (x) { bare = String(x.message); }
    return Response.json({ sum, bare, probe: probe((b) => { env.unsafe.newWasmModule(b); return true; }) });
  },
};
