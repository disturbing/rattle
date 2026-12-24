// Serves this folder on 127.0.0.1:18788 and prints what the page reports. Ends after the first report.
import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
const kinds = { html: 'text/html', mjs: 'text/javascript', wasm: 'application/wasm' };
const server = createServer(async (q, a) => {
  if (q.method === 'POST') { let s = ''; for await (const c of q) s += c; console.log(s); a.end(); server.close(); setTimeout(() => process.exit(0), 200); return; }
  const name = q.url.slice(1);
  if (!/^[a-z]+\.(html|mjs|wasm)$/.test(name)) { a.writeHead(404).end(); return; }
  try { const b = await readFile(new URL(name, import.meta.url)); a.writeHead(200, { 'content-type': kinds[name.split('.')[1]] }).end(b); } catch { a.writeHead(404).end(); }
});
server.listen(18788, '127.0.0.1');
setTimeout(() => process.exit(1), 40000);
