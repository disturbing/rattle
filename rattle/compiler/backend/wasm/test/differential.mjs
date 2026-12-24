// Runs random programs in the AnTT model and in Node's engine, and compares what they leave.
//   node differential.mjs FIRST_SEED MODULES
// Both run the same bytes: the model's own encoder makes them.
import { execFileSync } from 'node:child_process';
import { mkdirSync, writeFileSync } from 'node:fs';

const [first, count] = process.argv.slice(2).map(Number);
const root = new URL('..', import.meta.url).pathname;
const rattle = process.env.RATTLE ?? `${root}../ext/rattle/rattle`;
const antt = process.env.ANTT ?? `${rattle}/build/cargo/release/antt`;
const CALLS = 6;
const IMPORTS = 2; // functions of the host's, which come first

let state;
const random = (n) => { // mulberry32
  state = (state + 0x6d2b79f5) | 0;
  let t = Math.imul(state ^ (state >>> 15), 1 | state);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) % n;
};
const pick = (xs) => xs[random(xs.length)];
const chance = (percent) => random(100) < percent;
const wide = () => (BigInt(random(2 ** 32)) << 32n) | BigInt(random(2 ** 32));
const bits = (ty) => (/32/.test(ty) ? 32n : 64n);
const isFloat = (ty) => ty[0] === 'f';
const view = new DataView(new ArrayBuffer(8));
const toBits = (ty, x) => (ty === 'f32' ? (view.setFloat32(0, x), BigInt(view.getUint32(0))) : (view.setFloat64(0, x), view.getBigUint64(0)));
const fromBits = (ty, n) => (ty === 'f32' ? (view.setUint32(0, Number(n)), view.getFloat32(0)) : (view.setBigUint64(0, n), view.getFloat64(0)));
const number = (ty, nan = true) => {
  if (isFloat(ty)) {
    const n = pick([
      () => toBits(ty, random(20) - 10), () => toBits(ty, (random(2000) - 1000) / 8), () => wide() % (1n << bits(ty)),
      () => toBits(ty, pick([0, -0, 0.5, -0.5, 1.5, 2.5, -2.5, Infinity, -Infinity, 1e-40, 3.4e38, 2 ** 31, -(2 ** 31), 2 ** 32, 2 ** 63, -(2 ** 63), 2 ** 64, 2 ** 31 - 1, 0.1])),
      () => toBits(ty, 2 ** random(80) * (chance(50) ? 1 : -1) + random(3)), () => BigInt(random(5)),
      () => (nan ? pick(ty === 'f32' ? [0x7fc00000n, 0xffc00000n, 0x7fa00001n, 0xffc12345n]
        : [0x7ff8000000000000n, 0xfff8000000000000n, 0x7ff0000000000001n, 0xfff8000000012345n]) : 0n),
    ])();
    return nan || !Number.isNaN(fromBits(ty, n)) ? n : 0n;
  }
  const w = bits(ty);
  const top = 1n << w;
  const n = pick([
    () => BigInt(random(20)), () => top - 1n - BigInt(random(20)), () => top / 2n - BigInt(random(3)),
    () => top / 2n + BigInt(random(3)), () => wide() % top, () => 1n << BigInt(random(Number(w))),
    () => 0xffffffffn - BigInt(random(2)),
  ])();
  return n % top;
};
const INTS = ['i32', 'i64'], FLOATS = ['f32', 'f64'];
const TY = [...INTS, ...INTS, ...FLOATS];
const WORDS = [0, 8, 16, 24, 32, 40, 48, 56, 64, 72, 65520, 65528];

function generate(seed) {
  state = seed * 7919 + 13;
  const globals = Array.from({ length: 3 }, () => { const ty = pick(TY); return [ty, number(ty)]; });
  const functions = [];
  const signature = () => ({
    parameters: Array.from({ length: random(4) }, () => pick(TY)),
    result: chance(80) ? pick(TY) : null,
  });
  const imports = Array.from({ length: IMPORTS }, () => ({
    parameters: Array.from({ length: random(3) }, () => pick(INTS)), // JavaScript hides a NaN's bits
    result: chance(80) ? pick(TY) : null,
  }));
  const total = 3 + random(3);
  const types = Array.from({ length: total }, signature);
  const table = Array.from({ length: 6 }, () => (chance(80) ? random(total) : null));
  const segments = Array.from({ length: random(3) }, () => ({ start: pick([random(80), 65526]), contents: Array.from({ length: 1 + random(9) }, () => random(256)) }));

  for (let x = 0; x < total; x++) {
    const type = types[x];
    const locals = Array.from({ length: 3 }, () => pick(TY));
    const COUNTERS = 3;
    const all = [...type.parameters, ...locals];
    const counter = all.length;
    let counters = 0;
    let budget = 90;
    const used = [];
    const op = (s) => { used.push(/^(unary|binary|compare|load|store|float_unary|float_binary|float_compare|change|load_float|store_float) /.test(s) ? s.replace(/ \d+$/, '') : s.split(' ')[0]); return s; };
    const of = (ty, pool) => pool.map((t, i) => [t, i]).filter(([t]) => t === ty).map(([, i]) => i);
    const constant = (ty) => [`const (${anttValue([ty, number(ty)])})`];
    const result = (ty) => `(record { parameters = []; results = [ ${anttTy(ty)} ] })`;

    const address = (d) => (chance(88) ? [`const (i32_of ${random(80)})`]
      : chance(75) ? [`const (i32_of ${65536 - random(12)})`] : value('i32', d));
    const offset = () => (chance(98) ? random(12) : pick([65530, 4294967295]));

    // An engine may choose a NaN's bits, so a NaN from arithmetic becomes 1.5 before anything sees it.
    const settled = (ty) => {
      const t = all.length + 3 + FLOATS.indexOf(ty);
      return [`local_tee ${t}`, `const (float_of ${ty} ${toBits(ty, 1.5)})`, `local_get ${t}`, `local_get ${t}`,
        `float_compare ${ty} equal`, 'select'];
    };
    const floats = (ty, v, d, labels) => pick([
      () => [...v(ty), ...v(ty), op(`float_binary ${ty} ${pick(['plus', 'minus', 'times', 'over', 'minimum', 'maximum'])}`), ...settled(ty)],
      () => [...v(ty), ...v(ty), op(`float_binary ${ty} ${pick(['plus', 'minus', 'times', 'over', 'minimum', 'maximum'])}`), ...settled(ty)],
      () => [...v(ty), ...v(ty), op(`float_binary ${ty} copysign`)],
      () => [...v(ty), op(`float_unary ${ty} ${pick(['abs', 'neg'])}`)],
      () => [...v(ty), op(`float_unary ${ty} ${pick(['ceil', 'floor', 'trunc', 'nearest', 'sqrt'])}`), ...settled(ty)],
      () => { const from = pick(INTS); return [...v(from), op(`change (convert ${ty} ${from} ${pick(['signed', 'unsigned'])})`)]; },
      () => (ty === 'f32' ? [...v('f64'), op('change demote'), ...settled(ty)] : [...v('f32'), op('change promote'), ...settled(ty)]),
      () => [...v(ty === 'f32' ? 'i32' : 'i64'), op(`change (to_float ${ty})`)],
      () => [...address(d - 1), op(`load_float ${ty} ${offset()}`)],
      () => [...v(ty), ...v(ty), ...v('i32'), op('select')],
      () => { const mine = of(ty, all); return mine.length ? [...v(ty), op(`local_tee ${pick(mine)}`)] : constant(ty); },
      () => [op(`block ${result(ty)} ${code([...body(d - 1, [ty, ...labels]), ...value(ty, d - 1, [ty, ...labels])])}`)],
      () => {
        const found = types.map((t, i) => [t, i]).filter(([t, i]) => i < x && t.result === ty);
        return found.length ? called(pick(found)[1], d, labels) : constant(ty);
      },
      () => asked(ty, d, labels),
    ])();
    const asked = (ty, d, labels) => {
      const found = imports.flatMap((t, i) => (t.result === ty ? [i] : []));
      if (!found.length) return ty ? constant(ty) : [];
      const i = pick(found);
      return [...imports[i].parameters.flatMap((t) => value(t, d - 1, labels)), `call ${i}`, ...(used.push('call to the host'), [])];
    };

    // labels: result types of the enclosing labels, innermost first (null: nothing, for a loop)
    const value = (ty, d, labels = []) => {
      budget--;
      if (d <= 0 || budget <= 0) {
        const mine = of(ty, all);
        const shared = of(ty, globals.map(([t]) => t));
        if (mine.length && chance(60)) return [op(`local_get ${pick(mine)}`)];
        if (shared.length && chance(30)) return [op(`global_get ${pick(shared)}`)];
        return constant(ty);
      }
      const v = (t) => value(t, d - 1, labels);
      if (isFloat(ty)) return floats(ty, v, d, labels);
      return pick([
        () => {
          const o = pick(['add', 'sub', 'mul', 'and', 'or', 'xor', 'shl', 'rotl', 'rotr', '(shr signed)',
            '(shr unsigned)', '(div signed)', '(div unsigned)', '(rem signed)', '(rem unsigned)']);
          const safe = /div|rem/.test(o) && chance(85); // mostly not by zero
          if (/div signed|rem signed/.test(o) && chance(12)) {
            return [`const (${ty}_of ${1n << (bits(ty) - 1n)})`, `const (${ty}_of ${(1n << bits(ty)) - 1n})`,
              op(`binary ${ty} ${o}`)];
          }
          return [...v(ty), ...v(ty), ...(safe ? [`const (${ty}_of 1)`, `binary ${ty} or`] : []),
            op(`binary ${ty} ${o}`)];
        },
        () => {
          const o = pick(['add', 'sub', 'mul', 'xor', 'shl', '(shr signed)', '(shr unsigned)']);
          return [...v(ty), ...v(ty), op(`binary ${ty} ${o}`)];
        },
        () => [...v(ty), op(`unary ${ty} ${pick(['clz', 'ctz', 'popcnt'])}`)],
        () => {
          if (chance(30)) {
            const f = pick(FLOATS);
            const flag = [...v(f), ...v(f), op(`float_compare ${f} ${pick(['equal', 'unequal', 'less', 'greater', 'at_most', 'at_least'])}`)];
            return ty === 'i32' ? flag : [...flag, 'change (extend_i32 unsigned)'];
          }
          const t = pick(INTS);
          const c = pick(['eq', 'ne', ...['lt', 'gt', 'le', 'ge'].flatMap((o) => [`(${o} signed)`, `(${o} unsigned)`])]);
          const flag = chance(80) ? [...v(t), ...v(t), op(`compare ${t} ${c}`)] : [...v(t), op(`eqz ${t}`)];
          return ty === 'i32' ? flag : [...flag, op('change (extend_i32 unsigned)')];
        },
        () => (ty === 'i32' ? [...v('i64'), op('change wrap_i64')]
          : [...v('i32'), op(`change (extend_i32 ${pick(['signed', 'unsigned'])})`)]),
        () => [...v(ty), op(`change (extend_low ${ty} ${pick(ty === 'i32' ? ['bits8', 'bits16'] : ['bits8', 'bits16', 'bits32'])})`)],
        ...Array(2).fill(() => {
          const f = pick(FLOATS);
          return [...v(f), op(`change (truncate_saturating ${ty} ${f} ${pick(['signed', 'unsigned'])})`)];
        }),
        () => { const f = pick(FLOATS); return [...v(f), ...(chance(80) ? [`const (float_of ${f} ${toBits(f, 100)})`, `float_binary ${f} minimum`, `const (float_of ${f} 0)`, `float_binary ${f} maximum`, ...settled(f)] : []), op(`change (truncate ${ty} ${f} ${pick(['signed', 'unsigned'])})`)]; },
        () => { const f = ty === 'i32' ? 'f32' : 'f64'; return [...v(f), op(`change (to_int ${f})`)]; },
        () => asked(ty, d, labels),
        () => {
          const w = pick(ty === 'i32' ? ['bits8', 'bits16', 'bits32'] : ['bits8', 'bits16', 'bits32', 'bits64']);
          // A load as wide as its type has no sign.
          const s = w === `bits${bits(ty)}` ? 'unsigned' : pick(['signed', 'unsigned']);
          return [...address(d - 1), op(`load ${ty} ${w} ${s} ${offset()}`)];
        },
        () => [...v(ty), ...v(ty), ...v('i32'), op('select')],
        () => {
          const mine = of(ty, all);
          return mine.length ? [...v(ty), op(`local_tee ${pick(mine)}`)] : constant(ty);
        },
        () => (ty === 'i32' ? [op('memory_size')] : constant(ty)),
        () => [op(`block ${result(ty)} ${code([...body(d - 1, [ty, ...labels]), ...value(ty, d - 1, [ty, ...labels])])}`)],
        () => [...v('i32'), op(`if ${result(ty)} ${code(value(ty, d - 1, [ty, ...labels]))} ${code(value(ty, d - 1, [ty, ...labels]))}`)],
        () => {
          const found = types.map((t, i) => [t, i]).filter(([t, i]) => i < x && t.result === ty);
          return found.length ? called(pick(found)[1], d, labels) : constant(ty);
        },
        () => {
          const found = types.map((t, i) => [t, i]).filter(([t, i]) => i < x && t.result === ty);
          return found.length ? indirect(pick(found)[1], d, labels) : constant(ty);
        },
      ])();
    };
    const parameters = (i, d, labels) => types[i].parameters.flatMap((t) => value(t, d - 1, labels));
    const called = (i, d, labels) => [...parameters(i, d, labels), op(`call ${i + IMPORTS}`)];
    const indirect = (i, d, labels) => {
      // Entries at or above x would recurse; only a function that is below is called by its entry.
      const at = table.flatMap((t, n) => (t === i ? [n] : []));
      const differs = (t) => t === null || JSON.stringify(types[t]) !== JSON.stringify(types[i]);
      const wrong = table.flatMap((t, n) => (differs(t) ? [n] : []));
      const n = at.length && chance(85) ? pick(at) : wrong.length && chance(70) ? pick(wrong) : 6 + random(3);
      return [...parameters(i, d, labels), `const (i32_of ${n})`, op(`call_indirect ${anttType(types[i])}`)];
    };
    const statement = (d, labels) => {
      budget--;
      const v = (t) => value(t, Math.min(d, 2), labels);
      const exits = labels.flatMap((t, i) => (t === null ? [i] : []));
      return pick([
        () => { const i = random(all.length); return [...v(all[i]), op(`local_set ${i}`)]; },
        () => { const i = random(all.length); return [...v(all[i]), op(`local_set ${i}`)]; },
        () => { const i = random(3); return [...v(globals[i][0]), op(`global_set ${i}`)]; },
        ...Array(3).fill(() => {
          const ty = pick(TY);
          if (isFloat(ty)) return [...address(1), ...v(ty), op(`store_float ${ty} ${offset()}`)];
          const w = pick(ty === 'i32' ? ['bits8', 'bits16', 'bits32'] : ['bits8', 'bits16', 'bits32', 'bits64']);
          return [...address(1), ...v(ty), op(`store ${ty} ${w} ${offset()}`)];
        }),
        () => [...v(pick(TY)), op('drop')],
        () => [op('nop')],
        () => [...address(1), ...address(1), `const (i32_of ${random(chance(90) ? 30 : 70000)})`, op('memory_copy')],
        () => [...address(1), ...v('i32'), `const (i32_of ${random(chance(90) ? 30 : 70000)})`, op('memory_fill')],
        () => asked(null, d, labels),
        () => { // a block that takes an argument and leaves two values
          const [a, b] = [pick(INTS), pick(TY)];
          return [...v(a), op(`block (record { parameters = [ ${anttTy(a)} ]; results = [ ${anttTy(a)}, ${anttTy(b)} ] }) ${code([...value(b, Math.min(d, 2) - 1, ['pair', ...labels])])}`), 'drop', 'drop'];
        },
        () => (d > 0 ? [op(`block plain ${code(body(d - 1, [null, ...labels]))}`)] : []),
        () => (d > 0 ? [...v('i32'), op(`if plain ${code(body(d - 1, [null, ...labels]))} ${code(body(d - 1, [null, ...labels]))}`)] : []),
        ...Array(2).fill(() => {
          if (d <= 0 || counters >= COUNTERS) return [];
          const c = counter + counters++;
          return [`const (i32_of ${1 + random(5)})`, `local_set ${c}`, op(`loop plain ${code([
            ...body(d - 1, ['loop', ...labels]),
            `local_get ${c}`, 'const (i32_of 1)', 'binary i32 sub', `local_tee ${c}`, 'br_if 0'])}`)];
        }),
        () => (exits.length ? [...v('i32'), op(`br_if ${pick(exits)}`)] : []),
        () => (exits.length && chance(50) ? [op(`br ${pick(exits)}`)] : []),
        () => (exits.length ? [...v('i32'), op(`br_table ${list(exits)} ${pick(exits)}`)] : []),
        () => (chance(15) ? [...(type.result ? v(type.result) : []), op('return')] : []),
        () => (chance(3) ? [op('unreachable')] : []),
        () => (chance(30) ? [`const (i32_of ${pick([0, 1, 1, 2, 5, 65536, 4294967295])})`, op('memory_grow'),
          of('i32', all).length ? `local_set ${pick(of('i32', all))}` : 'drop'] : []),
      ])();
    };
    const body = (d, labels) => {
      const out = [];
      for (let n = 1 + random(4); n > 0 && budget > 0; n--) {
        const next = statement(d, labels);
        out.push(...next);
        if (/^(br |return|unreachable)/.test(next.at(-1) ?? '')) break;
      }
      return out;
    };
    // The function's own label takes its result, so statements leave by it only without one.
    const main = [];
    for (let n = 0; n < 5; n++) main.push(...statement(3, [type.result]));
    if (type.result) main.push(...value(type.result, 3, [type.result]));
    functions.push({ type, locals: [...locals, 'i32', 'i32', 'i32', 'f32', 'f64'], body: main, used });
  }
  const calls = Array.from({ length: CALLS }, (_, i) => {
    const x = i < total ? total - 1 - i : random(total);
    return { x, arguments: types[x].parameters.map((ty) => [ty, number(ty, false)]) };
  });
  // The same module with one instruction less somewhere, which makes most of them invalid.
  const f = random(total), at = random(functions[f].body.length);
  const broken = { f, body: functions[f].body.filter((_, i) => i !== at) };
  return { imports, globals, functions, table, segments, calls, broken };
}

const code = (instrs) => `(${[...instrs, 'done'].join(' ⨾ ')})`;
const list = (xs) => `[${xs.length ? ` ${xs.join(', ')} ` : ''}]`;
const anttTy = (ty) => `${isFloat(ty) ? 'float' : 'int'} ${ty}`;
const anttValue = ([ty, n]) => (isFloat(ty) ? `float_of ${ty} ${n}` : `${ty}_of ${n}`);
const anttType = (t) => `(record { parameters = ${list(t.parameters.map(anttTy))}; results = ${list(t.result ? [anttTy(t.result)] : [])} })`;

function text(cases) {
  const out = [
    'from Prim.Native.Nat use ℕ', 'from Wasm.Observed use module_bytes, observed',
    `from Wasm.Syntax use
    Function, FunctionType, Module, Segment, Value, abs, add, and, at_least, at_most, binary, bits8, bits16, bits32,
    bits64, block, br, br_if, br_table, call, call_indirect, ceil, change, clz, compare, const, convert, copysign,
    ctz, demote, div, done, drop, eq, equal, eqz, extend_i32, extend_low, f32, f64, float, float_binary,
    float_compare, float_of, float_unary, floor, ge, global_get, global_set, greater, gt, i32, i32_of, i64, i64_of,
    if, int, le, less, load, load_float, local_get, local_set, local_tee, loop, lt, maximum, memory_copy,
    memory_fill, memory_grow, memory_size, minimum, minus, mul, ne, nearest, neg, nop, or, over, plain, plus,
    popcnt, promote, rem, return, rotl, rotr, select, shl, shr, signed, sqrt, store, store_float, sub, times,
    to_float, to_int, trunc, truncate, truncate_saturating, unary, unequal, unreachable, unsigned, wrap_i64, xor,
    ◌⨾◌`,
    'from std.List use List, [], ◌∷◌', 'from std.Option use Option, none, some', '',
  ];
  cases.forEach((c, k) => {
    c.functions.forEach((f, i) => out.push(`f${k}_${i} : Function`, `f${k}_${i} = record {
  type = ${anttType(f.type)};
  locals = ${list(f.locals.map(anttTy))};
  body = ${code(f.body)};
}`, ''));
    const g = c.functions[c.broken.f];
    out.push(`h${k} : Function`, `h${k} = record f${k}_${c.broken.f} { body = ${code(c.broken.body)} }`, '');
    out.push(`m${k} : Module`, `m${k} = record {
  imports = ${list(c.imports.map(anttType))};
  functions = ${list(c.functions.map((_, i) => `f${k}_${i}`))};
  table = ${list(c.table.map((t) => (t === null ? 'none' : `some ${t + IMPORTS}`)))};
  globals = ${list(c.globals.map(anttValue))};
  pages = 1;
  max_pages = 4;
  data_segments = ${list(c.segments.map((s) => `record { start = ${s.start}; contents = ${list(s.contents)} }`))};
}`, '', `b${k} : Module`, `b${k} = record m${k} { functions = ${list(c.functions.map((_, i) => (i === c.broken.f ? `h${k}` : `f${k}_${i}`)))} }`, '');
  });
  const results = cases.flatMap((c, k) => [`module_bytes m${k}`, `module_bytes b${k}`,
    ...c.calls.map(({ x, arguments: a }) =>
      // The stack has the last argument on top.
      `observed m${k} ${x} ${list(a.map(anttValue).reverse())} ${list(WORDS)}`)]);
  out.push('pub results : List (List ℕ)', `results = [\n  ${results.join(',\n  ')}\n]`, '');
  return out.join('\n');
}

// Only whether a result is a NaN can be compared, since JavaScript hides its bits.
const plainNan = (ty, n) => (isFloat(ty) && Number.isNaN(fromBits(ty, BigInt(n))) ? 'nan' : `${n}`);
const unsigned = (ty, n) => (isFloat(ty) ? toBits(ty, n) : BigInt.asUintN(ty === 'i32' ? 32 : 64, BigInt(n)));
const toEngine = (ty, n) => (isFloat(ty) ? fromBits(ty, n) : ty === 'i32' ? Number(n) | 0 : BigInt.asIntN(64, n));

function engine(bytes, c, { x, arguments: a }) {
  const requests = [];
  let asked = 0n;
  // The same host as `Wasm.Observed.test_host`.
  const host = Object.fromEntries(c.imports.map((type, i) => [`${i}`, (...given) => {
    const numbers = given.map((n, j) => unsigned(type.parameters[j], n));
    requests.push(i, ...numbers);
    const seed = numbers.reduce((s, n) => s + n, asked++);
    new DataView(e.m.buffer).setUint8(Number(seed % 1000n), Number(seed % 256n));
    const ty = type.result;
    return ty ? toEngine(ty, isFloat(ty) ? seed % 1000n : seed % (1n << bits(ty))) : undefined;
  }]));
  const e = new WebAssembly.Instance(new WebAssembly.Module(new Uint8Array(bytes)), { host }).exports;
  let result;
  try {
    result = e[`f${x}`](...a.map(([ty, n]) => toEngine(ty, n)));
  } catch (error) {
    if (!(error instanceof WebAssembly.RuntimeError)) throw error;
    return ['1', error.message];
  }
  const ty = c.functions[x].type.result;
  const memory = new DataView(e.m.buffer);
  return [[0n, BigInt(e.m.buffer.byteLength / 65536), ...(ty ? [plainNan(ty, unsigned(ty, result))] : []),
    ...c.globals.map(([t], i) => plainNan(t, unsigned(t, e[`g${i}`].value))),
    ...WORDS.map((at) => memory.getBigUint64(at, true)), ...requests].join(' ')];
}

// The model's list, with its NaNs made plain too.
function plainModel(seen, c, { x }) {
  if (seen[0] !== '0') return seen.join(' ');
  const tys = [...(c.functions[x].type.result ? [c.functions[x].type.result] : []), ...c.globals.map(([t]) => t)];
  return seen.map((n, i) => (i >= 2 && i - 2 < tys.length ? plainNan(tys[i - 2], n) : n)).join(' ');
}

const cases = Array.from({ length: count }, (_, i) => generate(first + i));
const directory = `${process.env.OUT ?? `${root}out`}/random${first}`;
mkdirSync(`${directory}/src`, { recursive: true });
const project = { name: 'WasmTest', mounts: { native: `${rattle}/antt/lib/native`,
  std: `${rattle}/antt/lib`, Wasm: process.env.MODEL ?? `${root}model` }, 'native-extensions': ['nat'] };
writeFileSync(`${directory}/antt-project.json`, JSON.stringify(project));
writeFileSync(`${directory}/src/Lib.antt`, text(cases));
const printed = execFileSync(antt, ['nf', '--whole', '--memory-limit', '3GiB', '--step-limit', '4000000000', 'src/Lib.antt', 'results'], {
  cwd: directory, encoding: 'utf8', maxBuffer: 1 << 28, stdio: ['ignore', 'pipe', 'inherit'],
  env: { ...process.env, ANTT_CACHE_DIR: `${root}.cache` } });
writeFileSync(`${directory}/printed`, printed);
const lists = [...printed.matchAll(/\((\d[\d\s∷]*)∷ \[\]\)/g)].map((m) => m[1].match(/\d+/g));
const PARTS = CALLS + 2;
if (lists.length !== count * PARTS) throw new Error(`${lists.length} lists`);

const endings = {}, used = {};
let failures = 0, valid = 0, invalid = 0;
cases.forEach((c, k) => {
  const [[is_valid, ...bytes], [broken_valid, ...broken], ...seen] = lists.slice(k * PARTS, (k + 1) * PARTS);
  const engine_says = WebAssembly.validate(new Uint8Array(broken.map(Number)));
  engine_says ? valid++ : invalid++;
  if (is_valid !== '1' || (broken_valid === '1') !== engine_says) {
    failures++;
    if (failures < 4) console.log(`seed ${first + k}: valid ${is_valid}; with one instruction less ${broken_valid}, engine ${engine_says}`);
  }
  c.functions.forEach((f) => f.used.forEach((o) => { used[o] = (used[o] ?? 0) + 1; }));
  c.calls.forEach((call, i) => {
    let expected;
    try { expected = engine(bytes.map(Number), c, call); } catch (error) { expected = [`${error}`]; }
    const model = plainModel(seen[i], c, call);
    const ending = expected[1] ?? 'finished';
    endings[ending] = (endings[ending] ?? 0) + 1;
    if (model !== expected[0]) {
      failures++;
      if (failures < 4) console.log(`seed ${first + k} call ${i} of f${call.x}\n  model  ${model}\n  engine ${expected}`);
    }
  });
});
console.log(JSON.stringify({ seeds: [first, first + count - 1], calls: count * CALLS, failures, valid, invalid, endings, kinds: Object.keys(used).length, used }));
process.exitCode = failures ? 1 : 0;
