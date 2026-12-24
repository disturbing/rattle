// node portable/run.mjs PROGRAM.wasm: runs a compiled Rattle program, with standard input, and prints
// its output, then its ending on standard error as `rattle interpret` does.
import { readFileSync } from 'node:fs';
import { run } from './host.mjs';

const stdin = new Uint8Array(readFileSync(0));
const result = await run(readFileSync(process.argv[2]), { stdin });
process.stdout.write(result.stdout);
process.stderr.write(result.stderr);
process.stderr.write(`${result.outcome}\n`);
