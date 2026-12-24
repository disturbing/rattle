import { probe } from './probe.mjs';
console.log(JSON.stringify(probe((b) => { new WebAssembly.Module(b); return true; })));
