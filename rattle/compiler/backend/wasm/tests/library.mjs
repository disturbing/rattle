#!/usr/bin/env node
// Copyright 2026 d-rattle contributors
// SPDX-License-Identifier: Apache-2.0

// library.mjs RATTLE WORK: tests `rattle build --unproved --target wasm32 --wasm-library` on the crates of tests/library,
// without -O3 and with it. WORK is a new folder.
//
// Neither the comparison with the AnTT backend nor any proof covers what a library module has beside its functions. So
// each crate is also built as a program, with a `main` that calls the same functions with the same arguments. The answers
// and the panics' texts have to be the same.
import { spawn, spawnSync } from 'node:child_process';
import { copyFileSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { createInterface } from 'node:readline';
import { fileURLToPath } from 'node:url';
import { run } from '../portable/host.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const library = resolve(here, '../../../../library');
const [rattle, work] = process.argv.slice(2).map((it) => resolve(it));
mkdirSync(work);
process.chdir(work);
const names = ['core', 'os', 'access', 'heap', 'global', 'alloc', 'std'];
const environment = { ...process.env, RATTLE_CACHE: join(work, 'kept') };
const CLEAN = 'note: no theorem covers the WebAssembly that this backend writes\nnote: this build checks no proof, so no theorem covers it\n';

let failures = 0, checks = 0;
const text = (it) => (typeof it === 'bigint' ? `${it}n` : JSON.stringify(it, (_, x) => (typeof x === 'bigint' ? `${x}n` : x)));
function same(what, got, wanted) {
  checks++;
  if (text(got) === text(wanted)) return;
  failures++;
  console.log(`FAILED ${what}\n  got    ${text(got)}\n  wanted ${text(wanted)}`);
}
function has(what, got, part) {
  checks++;
  if (String(got).includes(part)) return;
  failures++;
  console.log(`FAILED ${what}\n  got          ${text(got)}\n  doesn't have ${text(part)}`);
}

const words = (crate, source, output, options, below = []) => [
  'build', '--unproved', '--target', 'wasm32', '--library-crates', names.join(','), '--crate-name', crate,
  '--output', output, ...(crate.endsWith('_program') ? [] : ['--wasm-library']), ...options,
  ...names.map((it, index) => `${it}=${library}/${it}/src/lib.rt${names.slice(0, index).map((x) => `,${x}`).join('')}`),
  ...below.map((it) => `${it}=${here}/library/${it}/lib.rt,${names.join(',')}`),
  `${crate}=${source},${[...names, ...below].join(',')}`,
];
function build(crate, source, output, options, below) {
  rmSync(output, { force: true });
  const made = spawnSync(rattle, words(crate, source, output, options, below), { encoding: 'utf8', env: environment });
  return { ok: made.status === 0, notes: made.stderr, json: made.stdout, bytes: made.status === 0 ? readFileSync(output) : null };
}

/** An instance, as a host makes it. A panic is an exception with its text. */
function load(bytes) {
  const module = new WebAssembly.Module(bytes);
  same('imports', WebAssembly.Module.imports(module), [{ module: 'rattle', name: 'panic', kind: 'function' }]);
  let memory;
  const panic = (at, size) => { throw new Error(new TextDecoder('utf-8', { fatal: true }).decode(new Uint8Array(memory.buffer, at, size))); };
  const { exports } = new WebAssembly.Instance(module, { rattle: { panic } });
  memory = exports.memory;
  let grows = true;
  try { memory.grow(1); } catch { grows = false; }
  same('the memory grows', grows, false);
  return exports;
}
const attempt = (f) => { try { return f(); } catch (e) { return e instanceof WebAssembly.RuntimeError ? `trap: ${e.message}` : e.message; } };

/** What the same functions give in a program: `main`'s output, and its panic's text. */
async function asProgram(crate, main, level, below) {
  const source = `${crate}_program.rt`;
  writeFileSync(source, `${readFileSync(join(here, 'library', crate, 'lib.rt'), 'utf8')}\n#[unconfined]\nfn main() {\n${main}\n}\n`);
  const made = build(`${crate}_program`, source, `${crate}_program.wasm`, level, below);
  if (!made.ok) throw new Error(made.notes);
  return (stdin) => run(made.bytes, { stdin: new TextEncoder().encode(stdin ?? '') });
}
const decoded = (it) => new TextDecoder().decode(it);

const tests = {
  async numbers(level) {
    const made = build('numbers', join(here, 'library/numbers/lib.rt'), 'numbers.wasm', [...level, '--wasm-frame', '4096']);
    same('numbers: notes', made.notes, CLEAN);
    const it = load(made.bytes), at = BigInt(it.frame.value);
    same('numbers: exports', Object.keys(it).sort(), ['bytes_of', 'draw', 'frame', 'half', 'is_odd', 'late', 'low_i16', 'low_i8', 'low_u16', 'low_u8', 'memory', 'mixed', 'negated', 'nothing', 'root'].filter((x) => x !== 'draw'));
    const bytes = new Uint8Array(it.memory.buffer), view = new DataView(it.memory.buffer);
    for (let i = 0; i < 9; i++) bytes[it.frame.value + i] = 250 + i;
    const F = it.frame.value;
    view.setBigUint64(F + 1000, 77n, true); view.setBigUint64(F + 1008, 78n, true);
    view.setInt16(F + 1018, -7, true); view.setFloat64(F + 1040, 2.5, true);
    const answers = [
      it.mixed(200, -300, 0xfffffff0 | 0, -5n, 1.5, -2.25, 1, 9n, -4),
      it.low_u8(511), it.low_i8(511), it.low_u16(131071), it.low_i16(131071), it.negated(-2147483648), it.negated(5),
      it.is_odd(7n), it.is_odd(8n), it.half(3), it.root(2), it.nothing() === undefined,
      it.bytes_of(at, 9n, at + 100n, 4n), [0, 1, 2, 3, 4].map((i) => view.getUint32(F + 100 + 4 * i, true)),
      it.late(1n, 2n, 3n, 4n, at + 1000n, 2n, at + 1016n, 2n, at + 1032n, 1n, at + 1040n, 1n), view.getFloat32(F + 1032, true),
    ];
    const program = await asProgram('numbers', `
    println!("{}", mixed(200, -300, 0xfffffff0, -5, 1.5, -2.25, true, 9, -4));
    println!("{} {} {} {} {} {}", low_u8(511), low_i8(511), low_u16(131071), low_i16(131071), negated(i32::MIN), negated(5));
    println!("{} {} {} {}", is_odd(7), is_odd(8), half(3.0), root(2.0));
    nothing();
    let mut words = [0u32; 4];
    println!("{} {:?}", sum_bytes(&[250, 251, 252, 253, 254, 255, 0, 1, 2], &mut words), words);
    let mut out = [0f32];
    println!("{} {}", late(1, 2, 3, 4, &[77, 78], &[0, -7], &mut out, &[2.5]), out[0]);`, level);
    const [a, b, c, d, e, f, g, h, i, j, k, l, m, n, o, p] = answers;
    same('numbers: nothing', l, true);
    same('numbers: past the slice', n[4], 0);
    same('numbers: answers', `${a}\n${b} ${c} ${d} ${e} ${f} ${g}\n${!!h} ${!!i} ${j} ${k}\n${m} [${n.slice(0, 4).join(', ')}]\n${o} ${p}\n`, decoded((await program()).stdout));
    const wrong = (index, unit) => `argument ${index} of \`late\` isn't in the frame, or not on a multiple of ${unit} bytes`;
    const late = (...slices) => attempt(() => it.late(1n, 2n, 3n, 4n, ...slices));
    has('numbers: misaligned i16', late(at, 1n, at + 9n, 2n, at + 32n, 1n, at + 40n, 1n), wrong(6, 2));
    has('numbers: misaligned f32', late(at, 1n, at + 8n, 2n, at + 34n, 1n, at + 40n, 1n), wrong(7, 4));
    has('numbers: misaligned f64', late(at, 1n, at + 8n, 2n, at + 32n, 1n, at + 44n, 1n), wrong(8, 8));
    for (const [a, n] of [[at - 8n, 1n], [0n, 1n], [at + 4096n, 1n], [at, 513n], [at, 1n << 61n], [at, (1n << 61n) + 1n], [at, -1n], [-8n, 2n], [1n << 32n, 1n]]) {
      has(`numbers: outside ${a} ${n}`, late(a, n, at + 8n, 2n, at + 32n, 1n, at + 40n, 1n), wrong(5, 8));
    }
    same('numbers: an empty slice at null', attempt(() => it.bytes_of(0n, 0n, 0n, 0n)), 0n);
    has('numbers: overlap', attempt(() => it.bytes_of(at, 9n, at + 8n, 4n)), '`bytes_of` may change an argument that overlaps another');
    same('numbers: side by side', attempt(() => it.bytes_of(at + 200n, 8n, at + 208n, 4n)), 0n);
  },

  async game(level) {
    const size = 100 * 1024 * 1024 + 4096;
    const made = build('game', join(here, 'library/game/lib.rt'), 'game.wasm', [...level, '--wasm-frame', `${size}`, '--wasm-memory', `${1700 * 65536}`, '--stack-size', '16384']);
    same('game: notes', made.notes, CLEAN);
    same('game: a frame takes no room in the file', made.bytes.length < 200000, true);
    const it = load(made.bytes), F = it.frame.value, at = BigInt(F);
    same('game: pages', it.memory.buffer.byteLength, 1700 * 65536);
    same('game: the frame is on a multiple of 8', F % 8, 0);
    const big = 100 * 1024 * 1024 / 8;
    const all = new BigUint64Array(it.memory.buffer, F, big);
    all[big - 1] = 5n;
    same('game: a step over 100 MiB', it.step(at, BigInt(big), 3n), 0n);
    same('game: its last word', all[big - 1], BigInt.asUintN(64, (5n * 6364136223846793005n ^ 3n) + 6n));
    // Two states side by side, then the picture and the packet.
    const n = 64, side = (k) => at + BigInt(8 * n * k);
    const view = new BigUint64Array(it.memory.buffer, F, 4 * n);
    for (let i = 0; i < 4 * n; i++) view[i] = 0n;
    for (let i = 0; i < n; i++) { view[i] = BigInt(i * 7 % 13); view[n + i] = view[i] + BigInt(i % 3 ? 0 : i + 1); }
    const draw = () => it.draw(side(0), BigInt(n), side(1), BigInt(n), side(2), 10n, side(3), 1n);
    const drawn = [draw(), view[3 * n], ...view.slice(2 * n, 2 * n + 11)];
    const program = await asProgram('game', `
    let (mut before, mut now) = (Vec::new(), Vec::new());
    for i in 0..64u64 { before.push(i * 7 % 13); now.push(i * 7 % 13 + if i % 3 == 0 { i + 1 } else { 0 }); }
    let (mut view, mut packet) = ([0u64; 11], [0u64]);
    print!("{} ", draw(&before, &now, &mut view[..10], &mut packet));
    print!("{}", packet[0]);
    for x in view { print!(" {x}"); }
    let (first, second) = (calls(), calls());
    print!(" {first} {second}");`, level);
    // Statics last between calls, until the host puts the memory back.
    const kept = new Uint8Array(it.memory.buffer).slice(0, F);
    const twice = [it.calls(), it.calls()];
    same('game: draw as in a program', [...drawn, ...twice].join(' '), decoded((await program()).stdout));
    new Uint8Array(it.memory.buffer).set(kept);
    same('game: a call after the memory is back', it.calls(), 3n - 2n);
    has('game: overlap', attempt(() => it.draw(side(0), 64n, side(1), 64n, side(1), 10n, side(3), 1n)), 'overlaps');
    same('game: two that only read may overlap', attempt(() => it.draw(side(0), 64n, side(0), 64n, side(2), 10n, side(3), 1n)), 0n);
  },

  async panics(level) {
    const source = join(here, 'library/panics/lib.rt');
    // The same path in both builds, since the texts have it.
    copyFileSync(source, 'panics.rt');
    const made = build('panics', 'panics.rt', 'panics.wasm', [...level, '--wasm-memory', '1048576']);
    same('panics: notes', made.notes, CLEAN);
    const program = await asProgram('panics', `
    let mut line = String::new();
    std::io::stdin().read_line(&mut line).unwrap();
    println!("{}", fail(line.trim().parse().unwrap(), std::hint::black_box(0)));`, level);
    for (let which = 0; which < 13; which++) {
      const it = load(made.bytes);
      const { stderr } = await program(`${which}\n`);
      const wanted = decoded(stderr).replace('panics_program.rt', 'panics.rt');
      same(`panics: ${which}`, attempt(() => it.fail(which, 0)), wanted);
      has(`panics: ${which} has a place`, wanted, 'panicked at panics.rt:');
    }
    same('panics: abort', attempt(() => load(made.bytes).fail(13, 0)), 'panicked: aborted\n');
    has('panics: a full stack', attempt(() => load(made.bytes).fail(14, 0)), 'panicked: the stack is full');
    has('panics: a full memory', attempt(() => load(made.bytes).fail(15, 0)), 'panicked: out of memory');
  },

  async heap(level) {
    const made = build('heap_test', join(here, 'library/heap/lib.rt'), 'heap_test.wasm', [...level, '--wasm-memory', `${64 * 65536}`]);
    same('heap: notes', made.notes, CLEAN);
    const it = load(made.bytes), memory = new Uint8Array(it.memory.buffer), clean = memory.slice();
    const program = await asProgram('heap', `
    for (rounds, seed) in [(0, 1), (10, 2), (1000, 3), (5000, 4), (20000, 5)] { print!("{} ", work(rounds, seed)); }
    print!("{} {}", grow(200000), aligned());`, level);
    const wanted = decoded((await program()).stdout).replace('true', '1');
    for (let round = 0; round < 2; round++) {
      const got = [];
      const call = (f) => { got.push(attempt(f)); memory.set(clean); };
      for (const [rounds, seed] of [[0n, 1n], [10n, 2n], [1000n, 3n], [5000n, 4n], [20000n, 5n]]) call(() => BigInt.asUintN(64, it.work(rounds, seed)));
      call(() => it.grow(200000n));
      call(() => it.aligned());
      same(`heap: as with the usual one, round ${round}`, got.join(' '), wanted);
    }
    // Nothing but memory lasts, so a call after a reset does the same again.
    const after = () => { memory.set(clean); it.work(500n, 9n); return Buffer.from(memory).toString('latin1'); };
    checks++;
    if (after() !== after()) { failures++; console.log('FAILED heap: two calls after a reset leave another memory'); }
    memory.set(clean);
    has('heap: too much', attempt(() => it.grow(10000000n)), 'panicked: out of memory');
    memory.set(clean);
    same('heap: after that and a reset', it.grow(1000n), 499500n);
  },

  /** No optimizer may drop a check, even if nothing uses what it guards. */
  async checks(level) {
    const source = join(here, 'library/checks/lib.rt');
    copyFileSync(source, 'checks.rt');
    const made = build('checks', 'checks.rt', 'checks.wasm', [...level, '--wasm-frame', '4096'], ['below']);
    same('checks: notes', made.notes, CLEAN);
    const it = load(made.bytes), at = BigInt(it.frame.value);
    same('checks: the exports of this crate only', Object.keys(it).sort(), ['check', 'frame', 'memory', 'step', 'valid']);
    const program = await asProgram('checks', `
    let mut line = String::new();
    std::io::stdin().read_line(&mut line).unwrap();
    println!("{}", check(&mut [0; 4], line.trim().parse().unwrap(), std::hint::black_box(4000000000), std::hint::black_box(0)));`, level, ['below']);
    const below = (what, text) => {
      const line = readFileSync(join(here, 'library/below/lib.rt'), 'utf8').split('\n').findIndex((x) => x.endsWith(`// below: ${what}`)) + 1;
      return [`below/lib.rt:${line}:`, `\n${text}\n`];
    };
    const wanted = { 21: below('sum', 'attempt to add with overflow'), 22: below('at', 'index out of bounds: the len is 4 but the index is 7') };
    readFileSync(source, 'utf8').split('\n').forEach((line, index) => {
      const found = /^ +(\d+) => .*?\/\/ (.*)$/.exec(line);
      if (!found) return;
      const bare = found[2].replace('without a place: ', '');
      wanted[found[1]] = bare === found[2] ? [`panicked at checks.rt:${index + 1}:`, `\n${bare}\n`] : ['panicked: ', bare];
    });
    same('checks: all are marked', Object.keys(wanted).length, 25);
    for (const [which, [place, text]] of Object.entries(wanted)) {
      const got = attempt(() => load(made.bytes).check(at, 4n, +which, 4000000000, 0));
      has(`checks: ${which} has its place`, got, place);
      has(`checks: ${which} has its text`, got, text);
      same(`checks: ${which} as in a program`, got, decoded((await program(`${which}\n`)).stderr).replace('checks_program.rt', 'checks.rt'));
    }
    same('checks: none', it.check(at, 4n, 99, 1, 1), 1n);
    const state = new DataView(it.memory.buffer, it.frame.value, 64);
    state.setBigUint64(0, 4n, true); state.setBigUint64(32, 3n, true); state.setBigUint64(40, 30n, true);
    same('checks: a step gives nothing', it.step(at, 4n, at + 32n, 2n), undefined);
    same('checks: a step', [state.getBigUint64(0, true), state.getFloat64(8, true), it.valid(at, 4n)], [7n, 0.5, 1]);
    state.setFloat64(8, Infinity, true);
    same('checks: a state that is not valid', it.valid(at, 4n), 0);
  },

  async tables(level) {
    const source = join(here, 'library/tables/lib.rt');
    copyFileSync(source, 'tables.rt');
    const made = build('tables', 'tables.rt', 'tables.wasm', [...level, '--wasm-memory', '1048576']);
    same('tables: notes', made.notes, CLEAN);
    const it = load(made.bytes);
    const program = await asProgram('tables', 'print!("{} {} {}", areas(4), areas(5), areas(6));', level);
    same('tables: answers', [4n, 5n, 6n].map((n) => it.areas(n)).join(' '), decoded((await program()).stdout));
    // A section with the number 4 is a table.
    same('tables: not exported', Object.values(it).filter((x) => x instanceof WebAssembly.Table).length, 0);
    const text = attempt(() => load(made.bytes).long(600));
    same('tables: a long text ends between two characters', /^panicked at tables\.rt:\d+:\d+:\n\u00e9+\n$/.test(text), true);
    const size = new TextEncoder().encode(text).length;
    same('tables: a long text is as long as it can be', size <= 1024 && size > 1020, true);
    has('tables: a hook', attempt(() => load(made.bytes).hook()), 'has no panic hook');
  },

  async nans(level) {
    const source = join(here, 'library/nans/lib.rt');
    const it = load(build('nans', source, 'nans.wasm', [...level, '--wasm-canonical-nans']).bytes);
    const plain = load(build('nans', source, 'plain_nans.wasm', level).bytes);
    const kinds = [
      { f: (x, ...a) => x.single(...a) >>> 0, canonical: 0x7fc00000, isNan: (x) => (x & 0x7fffffff) > 0x7f800000,
        some: [0, 0x80000000, 0x3f800000, 0xbf800000, 0x7f7fffff, 1, 0x7f800000, 0xff800000, 0x7fc00000, 0xffc00000, 0x7f800001, 0xffabcdef, 0x40490fdb] },
      { f: (x, ...a) => BigInt.asUintN(64, x.double(...a)), canonical: 0x7ff8000000000000n, isNan: (x) => (x & 0x7fffffffffffffffn) > 0x7ff0000000000000n,
        some: [0n, 1n << 63n, 0x3ff0000000000000n, 0xbff0000000000000n, 0x7fefffffffffffffn, 1n, 0x7ff0000000000000n, 0xfff0000000000000n, 0x7ff8000000000000n, 0xfff8000000000000n, 0x7ff0000000000001n, 0xfff7abcdef012345n, 0x400921fb54442d18n] },
    ];
    for (const { f, canonical, isNan, some } of kinds) {
      for (let which = 0; which < 16; which++) {
        const wrong = [];
        for (const a of some) {
          for (const b of some) {
            const [got, usual] = [f(it, which, a, b), f(plain, which, a, b)];
            const isGood = which >= 12 || !isNan(got) ? got === usual : got === canonical || ([8, 9].includes(which) && (got === a || got === b));
            if (!isGood) wrong.push([a, b, got, usual]);
          }
        }
        same(`nans: operation ${which} of ${typeof canonical}`, wrong, []);
      }
      same('nans: a copy keeps its bits', some.map((a) => f(it, 15, a, a)), some);
    }
    same('nans: known', BigInt.asUintN(64, it.known()), 0x7ff8000000000000n);
    same('nans: unseen', [it.unseen(0), it.unseen(2)], [0, 3]);
  },

  /** An incremental build after each edit: the same bytes as a fresh one, and an error doesn't end it. */
  async session(level) {
    // An incremental build takes no -O3, for any target.
    if (level.length) return;
    const source = 'edited.rt', output = 'edited.wasm', options = [...level, '--wasm-frame', '4096'];
    const text = (body, more = '') => `#![dialect(Rust)]
#[unsafe(no_mangle)]
pub extern "C" fn step(frame: &mut [u64], control: u64) -> u64 { ${body} }
fn shown(n: u64) -> usize { format!("{n:?}").len() }
${more}`;
    writeFileSync(source, text('frame[0] += control; 0'));
    const session = spawn(rattle, [...words('edited', source, output, options), '--incremental'], { env: environment });
    let errors = '';
    session.stderr.on('data', (it) => { errors += it; });
    const lines = createInterface({ input: session.stdout })[Symbol.asyncIterator]();
    const next = async (what, body, more) => {
      if (body !== undefined) {
        writeFileSync(source, text(body, more));
        errors = '';
        session.stdin.write('\n');
      }
      const { value: answer } = await lines.next();
      const fresh = build('edited', source, 'fresh.wasm', options);
      same(`session, ${what}: builds`, answer !== undefined && !answer.includes('fail') && !answer.includes('error'), fresh.ok);
      if (fresh.ok) {
        checks++;
        if (Buffer.compare(readFileSync(output), fresh.bytes)) { failures++; console.log(`FAILED session, ${what}: other bytes than a fresh build`); }
        return load(fresh.bytes);
      }
      // The answer can come before the last of the text.
      for (let i = 0; i < 50 && !errors.includes('found') && !errors.includes('by '); i++) await new Promise((then) => setTimeout(then, 20));
      return { errors, fresh: fresh.notes };
    };
    try {
      const first = await next('at first');
      same('session: step', first.step(BigInt(first.frame.value), 1n, 5n), 0n);
      const other = await next('another number', 'frame[0] += control * 3; 7');
      same('session: the edit', other.step(BigInt(other.frame.value), 1n, 5n), 7n);
      const more = await next('a new export', 'frame[0] += control * 3; 7', '#[unsafe(no_mangle)] pub extern "C" fn draw(n: u32) -> u32 { n * 2 }');
      same('session: the new export', more.draw(21), 42);
      const refused = await next('a print', 'if control == 9 { println!("{control}"); } 7');
      has('session: a refused print', refused.errors, 'it makes the system call `write`');
      has('session: the way there', refused.errors, 'by edited::step > ');
      has('session: a fresh build says so too', refused.fresh, 'by edited::step > ');
      has('session: a mistake', (await next('a mistake', 'frame[0] += contrl; 7')).errors, 'contrl');
      const last = await next('the heap', 'frame[0] += shown(control) as u64; 7');
      last.step(BigInt(last.frame.value), 1n, 12345n);
      same('session: after both', new BigUint64Array(last.memory.buffer, last.frame.value, 1)[0], 5n);
    } finally {
      session.stdin.end();
    }
  },

  /** What a module can't have is a build error that shows the way there, unless no export reaches it. */
  async refused(level) {
    const text = (body) => `#![dialect(Rust)]
mod picture { pub fn show(n: u64) { if n > 7 { println!("{n}"); } } pub fn unused() { println!("never"); } }
mod clock { pub fn now() -> u64 { std::time::Instant::now().elapsed().as_secs() } }
mod save { pub fn all() -> usize { std::fs::read("save").map(|it| it.len()).unwrap_or(0) } }
fn each(n: u64, f: impl Fn(u64)) { for i in 0..n { f(i); } }
#[unsafe(no_mangle)]
pub extern "C" fn step(control: u64) -> u64 { ${body} }
`;
    const errors = (body, more = []) => {
      writeFileSync('refused.rt', text(body));
      return build('refused', 'refused.rt', 'refused.wasm', [...level, ...more]);
    };
    same('refused: nothing', errors('control + 1').notes, CLEAN);
    // The compiled library is kept, whatever the options of the module.
    same('refused: the library is kept', readdirSync(environment.RATTLE_CACHE).length > 0, true);
    const print = errors('picture::show(control); 0');
    same('refused: a print', print.ok, false);
    has('refused: a print', print.notes, '`refused::picture::show` uses `');
    has('refused: its call', print.notes, 'it makes the system call `write`');
    has('refused: its way', print.notes, 'by refused::step > refused::picture::show > std::');
    has('refused: through a closure', errors('each(control, |n| picture::show(n)); 0').notes, 'by refused::step > ');
    has('refused: the clock', errors('clock::now()').notes, 'it makes the system call `clock_gettime`');
    has('refused: a file', errors('save::all() as u64').notes, '`refused::save::all` uses `std::fs::read`: ');
    has('refused: a thread', errors('std::thread::spawn(|| 5u64).join().unwrap()').notes, 'it starts a thread');
    const two = errors('picture::show(clock::now()); 0').notes;
    has('refused: two places', two, '`refused::clock::now` uses `');
    has('refused: two places', two, '`refused::picture::show` uses `');
    const json = errors('picture::show(control); 0', ['--diagnostic-format', 'json']);
    has('refused: as JSON', JSON.stringify(JSON.parse(json.json)), 'by refused::step > refused::picture::show > std::');
    has('refused: no export', (writeFileSync('none.rt', '#![dialect(Rust)]\npub fn step() {}\n'), build('none', 'none.rt', 'none.wasm', level)).notes, 'needs a function that the crate exports');
    const taken = (name) => { writeFileSync('taken.rt', `#![dialect(Rust)]\n#[unsafe(no_mangle)]\npub extern "C" fn ${name}() {}\n`); return build('taken', 'taken.rt', 'taken.wasm', level).notes; };
    has('refused: a name', taken('memory'), 'exports its own `memory`');
    has('refused: a name', taken('frame'), 'exports its own `frame`');
    writeFileSync('twice.rt', '#![dialect(Rust)]\n#[unsafe(no_mangle)]\npub extern "C" fn a() {}\n#[unsafe(export_name = "a")]\npub extern "C" fn b() {}\n');
    has('refused: one name twice', build('twice', 'twice.rt', 'twice.wasm', level).notes, '`a`');
    writeFileSync('text.rt', '#![dialect(Rust)]\n#[unsafe(no_mangle)]\npub extern "C" fn say(a: &mut u64) {}\n');
    has('refused: a parameter', build('text', 'text.rt', 'text.wasm', level).notes, 'can call `say`');
    writeFileSync('small.rt', '#![dialect(Rust)]\n#[unsafe(no_mangle)]\npub extern "C" fn a() {}\n');
    has('refused: too little memory', build('small', 'small.rt', 'small.wasm', [...level, '--wasm-memory', '65536', '--wasm-frame', '100000']).notes, '`--wasm-memory 196608` is enough');
  },
};

const wanted = process.argv.slice(4);
for (const level of [[], ['-O3']]) {
  for (const [name, test] of Object.entries(tests)) {
    if (wanted.length && !wanted.includes(name)) continue;
    const before = failures;
    try { await test(level); } catch (e) { failures++; console.log(`FAILED ${name}: ${e.stack}`); }
    console.log(`${failures === before ? 'ok' : 'NOT OK'} ${name} ${level.join(' ')}`);
  }
}
console.log(`${checks} checks, ${failures} failed`);
process.exit(failures ? 1 : 0);
