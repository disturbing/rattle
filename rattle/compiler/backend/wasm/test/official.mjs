// Modified by d-rattle: it also reads the encoder's bytes back, and runs them in the engine.
//
// official.mjs NAME...: runs files of the official test suite (ext/testsuite) in the model.
//
// wabt turns a .wast file into binary modules and a list of commands. This script reads the modules
// into the model's syntax, and the model runs the commands. What the model has no words for is
// counted under its reason, never dropped silently.
//
// The model's encoder then writes each module. This script reads those bytes back, and what they say must be
// the module that the model was given. Node's engine runs them too, and must give what the suite expects.
import { execFileSync, spawnSync } from 'node:child_process';
import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';

const root = new URL('..', import.meta.url).pathname;
const rattle = process.env.RATTLE ?? `${root}../ext/rattle/rattle`;
const antt = process.env.ANTT ?? `${rattle}/build/cargo/release/antt`;
const lib = `${rattle}/antt/lib`;
const wast2json = `${root}ext/wabt/wabt-1.0.42/bin/wast2json`;

const CUT = 'a module that wabt cannot read';
class Unsupported extends Error {}
const no = (what) => { throw new Unsupported(what); };
const list = (xs) => (xs.length ? `[ ${xs.join(', ')} ]` : '[]');

// ---- Reading a binary module

const TYPES = { 0x7f: 'int i32', 0x7e: 'int i64', 0x7d: 'float f32', 0x7c: 'float f64' };
const S = ['signed', 'unsigned'], I = ['i32', 'i64'], F = ['f32', 'f64'];
const simple = new Map(); // opcode -> instruction
const put = (from, names) => names.forEach((n, i) => simple.set(from + i, n));
put(0x00, ['unreachable', 'nop']);
put(0x0f, ['return']); put(0x1a, ['drop', 'select']);
I.forEach((t, i) => {
  put([0x45, 0x50][i], [`eqz ${t}`, ...['eq', 'ne', '(lt signed)', '(lt unsigned)', '(gt signed)', '(gt unsigned)', '(le signed)',
    '(le unsigned)', '(ge signed)', '(ge unsigned)'].map((o) => `compare ${t} ${o}`)]);
  put([0x67, 0x79][i], ['clz', 'ctz', 'popcnt'].map((o) => `unary ${t} ${o}`));
  put([0x6a, 0x7c][i], ['add', 'sub', 'mul', '(div signed)', '(div unsigned)', '(rem signed)', '(rem unsigned)', 'and', 'or', 'xor',
    'shl', '(shr signed)', '(shr unsigned)', 'rotl', 'rotr'].map((o) => `binary ${t} ${o}`));
});
F.forEach((t, i) => {
  put([0x5b, 0x61][i], ['equal', 'unequal', 'less', 'greater', 'at_most', 'at_least'].map((o) => `float_compare ${t} ${o}`));
  put([0x8b, 0x99][i], [...['abs', 'neg', 'ceil', 'floor', 'trunc', 'nearest', 'sqrt'].map((o) => `float_unary ${t} ${o}`),
    ...['plus', 'minus', 'times', 'over', 'minimum', 'maximum', 'copysign'].map((o) => `float_binary ${t} ${o}`)]);
});
const four = (f) => F.flatMap((x) => S.map((s) => `change (${f(x)} ${s})`));
put(0xa7, ['change wrap_i64', ...four((f) => `truncate i32 ${f}`), 'change (extend_i32 signed)', 'change (extend_i32 unsigned)',
  ...four((f) => `truncate i64 ${f}`)]);
F.forEach((t, i) => put([0xb2, 0xb7][i], [...I.flatMap((x) => S.map((s) => `change (convert ${t} ${x} ${s})`)), ['change demote', 'change promote'][i]]));
put(0xbc, ['change (to_int f32)', 'change (to_int f64)', 'change (to_float f32)', 'change (to_float f64)',
  'change (extend_low i32 bits8)', 'change (extend_low i32 bits16)', 'change (extend_low i64 bits8)',
  'change (extend_low i64 bits16)', 'change (extend_low i64 bits32)']);
const memory = new Map();
[['load i32 bits32 unsigned', 4], ['load i64 bits64 unsigned', 8], ['load_float f32', 4], ['load_float f64', 8],
  ['load i32 bits8 signed', 1], ['load i32 bits8 unsigned', 1], ['load i32 bits16 signed', 2], ['load i32 bits16 unsigned', 2],
  ['load i64 bits8 signed', 1], ['load i64 bits8 unsigned', 1], ['load i64 bits16 signed', 2], ['load i64 bits16 unsigned', 2],
  ['load i64 bits32 signed', 4], ['load i64 bits32 unsigned', 4], ['store i32 bits32', 4], ['store i64 bits64', 8],
  ['store_float f32', 4], ['store_float f64', 8], ['store i32 bits8', 1], ['store i32 bits16', 2], ['store i64 bits8', 1],
  ['store i64 bits16', 2], ['store i64 bits32', 4]].forEach((m, i) => memory.set(0x28 + i, m));

const SPECTEST = { global_i32: 'i32_of 666', global_i64: 'i64_of 666',
  global_f32: `float_of f32 ${0x4426a666}`, global_f64: `float_of f64 ${0x4084d4cccccccccdn}` };

function read(bytes) {
  let at = 0;
  const byte = () => bytes[at++];
  const leb = (signed = false) => {
    let n = 0n, shift = 0n, b;
    do { b = byte(); n |= BigInt(b & 127) << shift; shift += 7n; } while (b & 128);
    return signed && b & 64 ? n - (1n << shift) : n;
  };
  const u = () => Number(leb());
  const many = (f) => Array.from({ length: u() }, f);
  const name = () => { const n = u(); at += n; return new TextDecoder('utf-8', { ignoreBOM: true }).decode(bytes.subarray(at - n, at)); };
  const little = (n) => { let x = 0n; for (let i = 0; i < n; i++) x |= BigInt(byte()) << BigInt(8 * i); return x; };
  const type = () => { const b = byte(); return TYPES[b] ?? no(b === 0x7b ? 'vectors' : 'references'); };
  const limits = () => {
    const flags = byte();
    if (flags & 4) no('64-bit memory or table'); if (flags > 1) no('threads or page sizes');
    return { least: u(), most: flags & 1 ? u() : null };
  };
  const tableType = () => { if (byte() !== 0x70) no('references'); return limits(); };
  const m = { types: [], imports: [], own: [], table: null, memory: null, globals: [], exports: new Map(), bodies: [], start: null, segments: [], elements: [] };
  const typeText = (t) => `(record { parameters = ${list(t.parameters)}; results = ${list(t.results)} })`;
  const typeAt = (i) => (m.types[i] ? typeText(m.types[i]) : no('unknown type index'));
  const constant = () => {
    let v = null;
    for (;;) {
      const op = byte();
      if (op === 0x0b) return v ?? no('constant expression');
      if (v !== null) no('constant expression');
      if (op === 0x41) v = `i32_of ${BigInt.asUintN(32, leb(true))}`;
      else if (op === 0x42) v = `i64_of ${BigInt.asUintN(64, leb(true))}`;
      else if (op === 0x43) v = `float_of f32 ${little(4)}`;
      else if (op === 0x44) v = `float_of f64 ${little(8)}`;
      else if (op === 0x23) v = m.globals[u()] ?? no('constant expression');
      else if (op === 0xd2) v = u();
      else if (op === 0xd0) { if (byte() !== 0x70) no('references'); v = 'none'; } else no('constant expression');
    }
  };
  const offset = () => { const v = constant(); return `${v}`.startsWith('i32_of ') ? Number(`${v}`.slice(7)) : no('constant expression'); };
  const memarg = (size) => { const a = u(); if (a >= 64) no('several memories'); if (2 ** a > size) no('alignment'); return u(); };
  const memoryZero = () => { if (byte() !== 0) no('several memories'); };
  // Reads code up to its `end` or `else`, and says which.
  const code = () => {
    const out = [];
    for (;;) {
      const op = byte();
      if (op === undefined) no('unfinished code');
      if (op === 0x0b || op === 0x05) return [out.map((i) => `${i} ⨾ `).join('') + 'done', op];
      if (simple.has(op)) { out.push(simple.get(op)); continue; }
      if (memory.has(op)) { const [i, size] = memory.get(op); out.push(`${i} ${memarg(size)}`); m.touches = true; continue; }
      if (op >= 0x02 && op <= 0x04) {
        const b = bytes[at];
        let t;
        if (b === 0x40) { at++; t = 'plain'; } else if (b & 0x40 && !(b & 0x80)) t = `(record { parameters = []; results = [ ${type()} ] })`;
        else t = typeAt(Number(leb(true)));
        const [body, end] = code();
        if (op !== 0x04) out.push(`${op === 0x02 ? 'block' : 'loop'} ${t} (${body})`);
        else out.push(`if ${t} (${body}) (${end === 0x05 ? code()[0] : 'done'})`);
        continue;
      }
      switch (op) {
        case 0x0c: out.push(`br ${u()}`); break;
        case 0x0d: out.push(`br_if ${u()}`); break;
        case 0x0e: { const ds = many(u); out.push(`br_table ${list(ds)} ${u()}`); break; }
        case 0x10: out.push(`call ${u()}`); break;
        case 0x11: { const t = typeAt(u()); if (u() !== 0) no('several tables'); out.push(`call_indirect ${t}`); m.calls_table = true; break; }
        case 0x1c: { const ts = many(type); if (ts.length !== 1) no('select of several'); out.push('select'); break; }
        case 0x20: out.push(`local_get ${u()}`); break;
        case 0x21: out.push(`local_set ${u()}`); break;
        case 0x22: out.push(`local_tee ${u()}`); break;
        case 0x23: out.push(`global_get ${u()}`); break;
        case 0x24: out.push(`global_set ${u()}`); m.sets_global = true; break;
        case 0x3f: memoryZero(); m.touches = true; out.push('memory_size'); break;
        case 0x40: memoryZero(); m.touches = true; out.push('memory_grow'); break;
        case 0x41: out.push(`const (i32_of ${BigInt.asUintN(32, leb(true))})`); break;
        case 0x42: out.push(`const (i64_of ${BigInt.asUintN(64, leb(true))})`); break;
        case 0x43: out.push(`const (float_of f32 ${little(4)})`); break;
        case 0x44: out.push(`const (float_of f64 ${little(8)})`); break;
        case 0xfc: {
          const sub = u();
          if (sub < 8) out.push(`change (truncate_saturating ${I[sub >> 2]} ${F[(sub >> 1) & 1]} ${S[sub & 1]})`);
          else if (sub === 10) { memoryZero(); memoryZero(); m.touches = true; out.push('memory_copy'); }
          else if (sub === 11) { memoryZero(); m.touches = true; out.push('memory_fill'); }
          else no(sub < 10 ? 'passive segments' : 'table instructions');
          break;
        }
        case 0x12: case 0x13: no('tail calls');
        case 0x14: case 0x15: case 0xd0: case 0xd1: case 0xd2: case 0xd3: case 0xd4: case 0xd5: case 0xd6: case 0x25: case 0x26: no('references');
        case 0x06: case 0x07: case 0x08: case 0x09: case 0x0a: case 0x18: case 0x19: case 0x1f: no('exceptions');
        case 0xfb: no('garbage collection'); case 0xfd: no('vectors'); case 0xfe: no('threads');
        default: no(`opcode ${op}`);
      }
    }
  };
  at = 8;
  while (at < bytes.length) {
    const id = byte(), size = u(), end = at + size;
    if (id === 1) many(() => {
      if (byte() !== 0x60) no('garbage collection');
      m.types.push({ parameters: many(type), results: many(type) });
    });
    else if (id === 2) many(() => {
      const from = name(), what = name(), kind = byte();
      if (from === CUT) no('modules that wabt cannot read');
      if (kind === 0) { const t = u(); if (!['spectest', 'host'].includes(from)) no('linked modules'); m.imports.push(typeAt(t)); }
      else if (kind === 1) { tableType(); if (!['spectest', 'host'].includes(from)) no('linked modules'); if (m.table) no('several tables'); m.table = Array(10).fill('none'); }
      else if (kind === 2) { limits(); if (!['spectest', 'host'].includes(from)) no('linked modules'); if (m.memory) no('several memories'); m.memory = { least: 1, most: 2 }; }
      else if (kind === 3) { type(); if (!byte()) m.fixed = true; if (!['spectest', 'host'].includes(from)) no('linked modules'); m.globals.push(SPECTEST[what] ?? no('linked modules')); }
      else no('exceptions');
    });
    else if (id === 3) m.own = many(u);
    else if (id === 4) many(() => { if (bytes[at] === 0x40) no('references'); const l = tableType(); if (l.most !== null && l.most < l.least) m.unsayable = 'table limits'; if (m.table) no('several tables'); if (l.least > 100000) no('huge table'); m.table = Array(l.least).fill('none'); });
    else if (id === 5) many(() => { const l = limits(); if (m.memory) no('several memories'); m.memory = l; });
    else if (id === 6) many(() => {
      const t = type(), changes = byte(), v = `${constant()}`;
      const same = v.startsWith(t.startsWith('int') ? `${t.slice(4)}_of ` : `float_of ${t.slice(6)} `);
      if (!same) no('constant expression');
      m.globals.push(v); if (!changes) m.fixed = true;
    });
    else if (id === 7) many(() => { const n = name(), e = { kind: byte(), index: u() }; if (m.exports.has(n)) m.unsayable = 'exports'; m.exports.set(n, e); });
    else if (id === 8) m.start = u();
    else if (id === 9) many(() => {
      const flags = u();
      let start = null;
      if (!(flags & 1)) { if (flags & 2 && u() !== 0) no('several tables'); start = offset(); } else if (flags & 2 && false) u();
      if (flags & 3 && !(flags & 4)) byte(); else if (flags & 3) { if (byte() !== 0x70) no('references'); }
      const contents = flags & 4 ? many(constant) : many(u);
      if (contents.some((x) => x !== 'none' && typeof x !== 'number')) no('constant expression');
      if (start !== null) m.elements.push({ start, contents });
    });
    else if (id === 10) many(() => {
      const stop = u() + at;
      const locals = many(() => { const n = u(), t = type(); if (n > 100000) no('many locals'); return Array(n).fill(t); }).flat();
      m.bodies.push({ locals, body: code()[0] });
      if (at !== stop) no('unfinished code');
    });
    else if (id === 11) many(() => {
      const flags = u();
      m.has_data = true;
      if (flags === 2 && u() !== 0) no('several memories');
      const start = flags & 1 ? null : offset();
      const contents = many(byte);
      if (start !== null) m.segments.push({ start, contents });
    });
    else if (id === 13) no('exceptions');
    at = end;
  }
  if (m.memory && m.memory.least > 65536) no('memory limits');
  for (const e of m.elements) {
    if (!m.table || e.start + e.contents.length > m.table.length) no('segment out of bounds');
    e.contents.forEach((x, i) => { m.table[e.start + i] = x === 'none' ? x : `some ${x}`; });
  }
  for (const s of m.segments) if (s.start + s.contents.length > (m.memory?.least ?? 0) * 65536) no('segment out of bounds');
  // The model has one memory, one table and only globals that change, so it cannot say these.
  const known = [m.imports.length + m.own.length, m.table ? 1 : 0, m.memory ? 1 : 0, m.globals.length];
  if ([...m.exports.values()].some((e) => e.index >= known[e.kind])) m.unsayable = 'exports';
  const begins = m.start === null ? null : m.start < m.imports.length ? m.imports[m.start] : typeText(m.types[m.own[m.start - m.imports.length]] ?? { parameters: [0], results: [] });
  if (begins && begins !== typeText({ parameters: [], results: [] })) m.unsayable = 'start function';
  m.unsayable ||= ((m.touches || m.has_data) && !m.memory && 'no memory') || (m.calls_table && !m.table && 'no table') || (m.sets_global && m.fixed && 'fixed global');
    m.text = `record {
  imports = ${list(m.imports)};
  functions = ${list(m.own.map((t, i) => `record { type = ${typeAt(t)}; locals = ${list(m.bodies[i].locals)}; body = ${m.bodies[i].body} }`))};
  table = ${list(m.table ?? [])};
  globals = ${list(m.globals)};
  pages = ${m.memory?.least ?? 0};
  max_pages = ${m.memory ? m.memory.most ?? 65536 : 0};
  data_segments = ${list(m.segments.map((s) => `record { start = ${s.start}; contents = ${list(s.contents)} }`))};
}`;
  return m;
}

// ---- From a .wast file to commands. A newer form that wabt cannot read is taken out and counted.

function commands(name, skipped, directory) {
  let text = readFileSync(`${root}ext/testsuite/${name}.wast`, 'utf8');
  for (let round = 0; round < 400; round++) {
    writeFileSync(`${directory}/${name}.wast`, text);
    const run = spawnSync(wast2json, ['--enable-all', `${name}.wast`, '-o', `${name}.json`], { cwd: directory, encoding: 'utf8' });
    if (run.status === 0) return JSON.parse(readFileSync(`${directory}/${name}.json`, 'utf8')).commands;
    const at = run.stderr.match(/\.wast:(\d+):(\d+)/);
    if (!at) throw new Error(run.stderr.slice(0, 300) || `wast2json: ${run.signal}`);
    // The top-level form around the error.
    let depth = 0, start = 0, row = 1, column = 0, cut = null, quoted = false;
    for (let i = 0; i < text.length && !cut; i++) {
      const c = text[i];
      if (c === '\n') { row++; column = 0; } else column++;
      if (quoted) { if (c === '\\') { i++; column++; } else if (c === '"') quoted = false; continue; }
      if (c === '"') { quoted = true; continue; }
      if (c === ';' && text[i + 1] === ';') { while (i + 1 < text.length && text[i + 1] !== '\n') { i++; column++; } continue; }
      if (c === '(' && text[i + 1] === ';') {
        let d = 0;
        do {
          if (text.startsWith('(;', i)) { d++; i += 2; column += 2; } else if (text.startsWith(';)', i)) { d--; i += 2; column += 2; }
          else { if (text[i] === '\n') { row++; column = 0; } else column++; i++; }
        } while (d);
        i--; continue;
      }
      if (c === '(' && depth++ === 0) start = i;
      if (c === ')' && --depth === 0 && (row > +at[1] || (row === +at[1] && column >= +at[2]))) cut = [start, i + 1];
    }
    if (!cut) throw new Error(run.stderr.slice(0, 300));
    const form = text.slice(...cut);
    const kind = /^\(\s*(\w+)/.exec(form)?.[1];
    skipped[`wabt cannot read (${kind})`] = (skipped[`wabt cannot read (${kind})`] ?? 0) + 1;
    // A module leaves a marker, so that the assertions about it do not go to the one before it.
    const marker = kind === 'module' ? `(module ${/^\(\s*module\s+(\$[^\s()]+)/.exec(form)?.[1] ?? ''} (import "${CUT}" "" (memory 1)))` : '';
    text = text.slice(0, cut[0]) + marker + form.replace(/[^\n]/g, '') + text.slice(cut[1]);
  }
  throw new Error('too many forms that wabt cannot read');
}

// ---- One file

const HEADER = `from Prim.Native.Nat use ℕ
from Wasm.Encoder use encoded
from Wasm.Interpreter use Host, finished, out_of_fuel, perform, trapping
from Wasm.Observed use bits_in, initial, module_bytes
from Wasm.Step use Store
from Wasm.Syntax use
    FloatTy, Function, FunctionType, Module, Segment, Value, abs, add, and, at_least, at_most, binary, bits16, bits32, bits64,
    bits8, block, br, br_if, br_table, call, call_indirect, ceil, change, clz, compare, const, convert, copysign, ctz,
    demote, div, done, drop, eq, equal, eqz, extend_i32, extend_low, f32, f64, float, float_binary, float_compare,
    float_of, float_unary, floor, ge, global_get, global_set, greater, gt, i32, i32_of, i64, i64_of, if, int, le, less,
    load, load_float, local_get, local_set, local_tee, loop, lt, maximum, memory_copy, memory_fill, memory_grow,
    memory_size, minimum, minus, mul, ne, nearest, neg, nop, or, over, plain, plus, popcnt, promote, rem, return, rotl,
    rotr, select, shl, shr, signed, sqrt, store, store_float, sub, times, to_float, to_int, trunc, truncate,
    truncate_saturating, unary, unequal, unreachable, unsigned, wrap_i64, xor, ◌⨾◌
from native.List use get_or
from std.List use List, [], reverse, ◌++◌, ◌∷◌
from std.Option use Option, none, some

data Action : Type 0 where
  invoke : (function : ℕ) → List Value → Action
  look : (global : ℕ) → Action

-- The suite's own host only prints.
quiet : Host
quiet _ _ _ memory = some (record { results = []; received = memory })

numbers : List Value → List ℕ
numbers [] = []
numbers (v ∷ rest) = bits_in v ∷ numbers rest

-- After a trap the next command finds the store as it was before the call.
session : Module → Store → List Action → List (List ℕ)
session _ _ [] = []
session m s (look x ∷ rest) = (0 ∷ [ bits_in (get_or s.globals x (i32_of 0)) ]) ∷ session m s rest
session m s (invoke x arguments ∷ rest) =
    elim (perform quiet m 200000 (record { store = s; locals = [] }) arguments (call x)) [
      | finished after vs ↦ (0 ∷ numbers (reverse vs)) ∷ session m after.store rest
      | trapping _ ↦ [ 1 ] ∷ session m s rest
      | out_of_fuel _ ↦ [ 2 ] ∷ session m s rest
      | _ ↦ [ 3 ] ∷ session m s rest
    ]
`;
const value = ({ type, value: v }) => (type === 'i32' || type === 'i64' ? `${type}_of ${v}` : F.includes(type) ? `float_of ${type} ${v}` : no('references'));
const agrees = ({ type, value: v }, n) => {
  if (!`${v}`.startsWith('nan:')) return BigInt(v) === n;
  const quiet = type === 'f32' ? 0x7fc00000n : 0x7ff8000000000000n;
  const plain = n & (type === 'f32' ? 0x7fffffffn : 0x7fffffffffffffffn);
  return v === 'nan:canonical' ? plain === quiet : (plain & quiet) === quiet;
};

// The encoder's bytes in the engine, against what the suite expects.
const view = new DataView(new ArrayBuffer(8));
const toJs = (t, v) => { const n = BigInt(v); if (t === 'i32') return Number(BigInt.asIntN(32, n)); if (t === 'i64') return BigInt.asIntN(64, n);
  if (t === 'f32') { view.setUint32(0, Number(n)); return view.getFloat32(0); } view.setBigUint64(0, n); return view.getFloat64(0); };
const fromJs = (t, x) => { if (t === 'i32') return BigInt.asUintN(32, BigInt(x)); if (t === 'i64') return BigInt.asUintN(64, x);
  if (t === 'f32') { view.setFloat32(0, x); return BigInt(view.getUint32(0)); } view.setFloat64(0, x); return view.getBigUint64(0); };
const isNan = (t, v) => `${v}`.startsWith('nan:') || (t[0] === 'f' && Number.isNaN(toJs(t, v)));
// JavaScript makes a signaling NaN quiet, so an action that takes one can't be asked for from here.
const isSignaling = (t, v) => t[0] === 'f' && Number.isNaN(toJs(t, v)) && !(BigInt(v) & (t === 'f32' ? 0x400000n : 0x8000000000000n));
function inEngine(m, u8, check, skip) {
  const host = Object.fromEntries(m.imports.map((_, i) => [`${i}`, () => {}]));
  let e; try { e = new WebAssembly.Instance(new WebAssembly.Module(u8), { host }).exports; } catch (x) { check(false, 'engine: instance', m.line, `${x}`); return; }
  for (const a of m.actions) {
    const { get, index, args } = a.raw ?? { index: m.start, args: [] };
    if (!get && index < m.imports.length) continue;
    if (args.some((v) => isSignaling(v.type, v.value))) { skip('engine: a signaling NaN'); continue; }
    let ending = 'returned', out;
    try { out = get ? e[`g${index}`].value : e[`f${index - m.imports.length}`](...args.map((v) => toJs(v.type, v.value))); }
    catch (x) { ending = x instanceof RangeError ? 'exhaustion' : x instanceof WebAssembly.RuntimeError ? 'trap' : `${x}`; }
    const values = out === undefined ? [] : Array.isArray(out) ? out : [out];
    const ok = a.expected === null ? ending === 'returned' : typeof a.expected === 'string' ? ending === a.expected
      : ending === 'returned' && values.length === a.expected.length
        && a.expected.every(({ type: t, value: v }, i) => (isNan(t, v) ? Number.isNaN(values[i]) : fromJs(t, values[i]) === BigInt(v)));
    check(ok, `engine: ${typeof a.expected === 'string' ? a.expected : 'result'}`, a.line, `${a.text.slice(0, 80)} ${ending} ${values}; expected ${JSON.stringify(a.expected)}`);
  }
}

function run(name) {
  const directory = `${process.env.OUT ?? `${root}out`}/official/${name}`;
  rmSync(directory, { recursive: true, force: true }); mkdirSync(`${directory}/src`, { recursive: true });
  const skipped = {}, failures = [], passed = {};
  const skip = (why, n = 1) => { skipped[why] = (skipped[why] ?? 0) + n; };
  const modules = [], invalid = [], named = {};
  let current = null, why = 'no module yet';
  // A module that is linked to others can change their memory and tables, which one module's model
  // does not see. From there on the others' answers mean nothing.
  const shared = new Set();
  const linked = () => { shared.forEach((m) => { m.changed = true; }); };
  for (const c of commands(name, skipped, directory)) {
    if (c.type === 'module' || c.type === 'module_definition') {
      try {
        current = { ...read(readFileSync(`${directory}/${c.filename}`)), line: c.line, actions: [] };
        if (current.start !== null) current.actions.push({ text: `invoke ${current.start} []`, line: c.line, expected: [] });
        modules.push(current); why = null;
      } catch (e) { if (!(e instanceof Unsupported)) throw e; current = null; why = e.message; skip(`module: ${why}`); linked(); }
      if (c.name) named[c.name] = [current, why];
    } else if (['assert_return', 'assert_trap', 'action', 'assert_exhaustion'].includes(c.type)) {
      const [target, reason] = c.action.module ? named[c.action.module] ?? [null, 'linked modules'] : [current, why];
      if (!target) { skip(reason); continue; }
      if (target.changed) { skip('linked modules'); continue; }
      try {
        const e = target.exports.get(c.action.field) ?? no('unknown export');
        const text = c.action.type === 'get' ? `look ${e.index}` : `invoke ${e.index} ${list(c.action.args.map(value).reverse())}`;
        const expected = c.type === 'assert_return' ? c.expected : c.type === 'action' ? null : c.type === 'assert_trap' ? 'trap' : 'exhaustion';
        if (Array.isArray(expected)) expected.forEach(value);
        target.actions.push({ text, line: c.line, expected, message: c.text, raw: { get: c.action.type === 'get', index: e.index, args: c.action.args ?? [] } });
      } catch (e) { if (!(e instanceof Unsupported)) throw e; skip(e.message); }
    } else if (c.type === 'assert_invalid') {
      if (c.module_type === 'text') { skip('invalid module: given as text that wabt refuses'); continue; }
      try {
        const m = read(readFileSync(`${directory}/${c.filename}`));
        if (m.unsayable) skip(`invalid module: ${m.unsayable}`); else invalid.push({ ...m, line: c.line, message: c.text });
      } catch (e) { if (!(e instanceof Unsupported)) throw e; skip(`invalid module: ${e.message}`); }
    } else if (c.type === 'register') { const m = c.name ? named[c.name]?.[0] : current; if (m) shared.add(m); } else {
      skip(c.type);
      if (['assert_unlinkable', 'assert_uninstantiable'].includes(c.type)) linked();
    }
  }
  const all = [...modules, ...invalid];
  if (!all.length) return { name, passed: 0, kinds: passed, skipped, failures };
  writeFileSync(`${directory}/antt-project.json`, JSON.stringify({ name: 'WasmOfficial',
    mounts: { native: `${lib}/native`, std: lib, Wasm: process.env.MODEL ?? `${root}model` }, 'native-extensions': ['nat'] }));
  writeFileSync(`${directory}/src/Lib.antt`, [HEADER,
    ...all.flatMap((m, k) => [`m${k} : Module`, `m${k} = ${m.text}`, '']),
    ...modules.flatMap((m, k) => [`a${k} : List Action`, `a${k} = ${list(m.actions.map((a) => a.text))}`, '']),
    'pub results : List (List ℕ)',
    `results = ${all.map((_, k) => `module_bytes m${k}`).join(' ∷ ')} ∷ (${[...modules.map((_, k) => `session m${k} (initial m${k}) a${k}`), '[]'].join(' ++ ')})`].join('\n'));
  const printed = execFileSync(antt, ['nf', '--whole', '--memory-limit', '3GiB', '--step-limit', '4000000000', 'src/Lib.antt', 'results'], {
    cwd: directory, encoding: 'utf8', maxBuffer: 1 << 28, timeout: +(process.env.LIMIT ?? 100) * 1000, stdio: ['ignore', 'pipe', 'pipe'],
    env: { ...process.env, ANTT_CACHE_DIR: `${root}.cache` } });
  const lists = [...printed.matchAll(/\((\d[\d\s∷]*)∷ \[\]\)/g)].map((m) => m[1].match(/\d+/g).map(BigInt));
  const wanted = all.length + modules.reduce((n, m) => n + m.actions.length, 0);
  if (lists.length !== wanted) throw new Error(`${lists.length} answers instead of ${wanted}: ${printed.slice(0, 300)}`);
  const check = (ok, kind, line, said) => { if (ok) passed[kind] = (passed[kind] ?? 0) + 1; else failures.push(`${name}.wast:${line} ${kind}: ${said}`); };
  let next = 0;
  modules.forEach((m) => {
    const [valid, ...bytes] = lists[next++];
    check(valid === 1n, 'valid module', m.line, 'the model calls it invalid');
    const u8 = new Uint8Array(bytes.map(Number));
    check(WebAssembly.validate(u8), 'encoded module', m.line, 'the engine refuses its encoding');
    let back; try { back = read(u8); } catch (e) { back = { text: `${e}` }; }
    check(back.text === m.text, 'encoding read back', m.line, `differs: ${back.text.slice(0, 400)} from ${m.text.slice(0, 400)}`);
    const different = new Set(back.types?.map((t) => JSON.stringify(t))); check(different.size === back.types?.length, 'each type once', m.line, 'a type is there twice');
    inEngine(m, u8, check, skip);
  });
  invalid.forEach((m) => check(lists[next++][0] === 0n, 'invalid module', m.line, `the model calls it valid (${m.message})`));
  modules.forEach((m) => m.actions.forEach((a) => {
    const [ending, ...values] = lists[next++];
    const said = `${a.text.slice(0, 80)} gave ${ending}: ${values}; expected ${JSON.stringify(a.expected)}`;
    if (a.expected === null) check(ending === 0n, 'action', a.line, said);
    else if (a.expected === 'trap') check(ending === 1n, 'trap', a.line, `${said} (${a.message})`);
    else if (a.expected === 'exhaustion') check(ending === 2n, 'exhaustion', a.line, said);
    else check(ending === 0n && values.length === a.expected.length && a.expected.every((e, i) => agrees(e, values[i])), 'result', a.line, said);
  }));
  return { name, passed: Object.values(passed).reduce((a, b) => a + b, 0), kinds: passed, skipped, failures };
}

for (const name of process.argv.slice(2)) {
  const begun = Date.now();
  let answer;
  try { answer = run(name); } catch (e) { answer = { name, broken: `${e.stderr || e}`.slice(0, 700) }; }
  console.log(JSON.stringify({ ...answer, seconds: (Date.now() - begun) / 1000 }));
}
