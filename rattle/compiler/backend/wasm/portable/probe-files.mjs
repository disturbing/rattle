// Writes each feature's module to a folder, for runtimes without JavaScript.
import { mkdirSync, writeFileSync } from 'node:fs';
import { features } from './probe.mjs';
mkdirSync(process.argv[2], { recursive: true });
Object.entries(features).forEach(([name, bytes]) => writeFileSync(`${process.argv[2]}/${name}.wasm`, new Uint8Array(bytes)));
