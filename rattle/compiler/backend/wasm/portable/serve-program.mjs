// node serve-program.mjs PROGRAM.wasm STDIN PORT: serves program-page.html, host.mjs, the program and
// its input on 127.0.0.1, prints the report that the page posts, and ends.
import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';

const [program, stdin, port] = process.argv.slice(2);
const files = {
  '/program-page.html': [new URL('program-page.html', import.meta.url), 'text/html'],
  '/host.mjs': [new URL('host.mjs', import.meta.url), 'text/javascript'],
  '/program.wasm': [program, 'application/wasm'],
  '/stdin': [stdin, 'application/octet-stream'],
};
const server = createServer(async (q, a) => {
  if (q.method === 'POST') {
    let s = '';
    for await (const c of q) s += c;
    console.log(s);
    a.end();
    server.close();
    setTimeout(() => process.exit(0), 100);
    return;
  }
  const found = files[q.url];
  if (!found) { a.writeHead(404).end(); return; }
  a.writeHead(200, { 'content-type': found[1] }).end(await readFile(found[0]));
});
server.listen(Number(port), '127.0.0.1');
setTimeout(() => process.exit(1), 60000);
