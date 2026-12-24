// Which features a runtime accepts: one tiny module for each. Works in any runtime with JavaScript.
const v = [0, 0x61, 0x73, 0x6d, 1, 0, 0, 0];
const part = (id, ...bytes) => [id, bytes.length, ...bytes];
const func = (type, code, before = [], after = []) => [
  ...v, ...part(1, 1, 0x60, ...type), ...part(3, 1, 0), ...before,
  ...part(10, 1, code.length + 2, 0, ...code, 0x0b), ...after];
const memory = part(5, 1, 0, 1);
export const features = {
  'version 1.0': func([0, 1, 0x7f], [0x41, 7]),
  'sign extension': func([1, 0x7f, 1, 0x7f], [0x20, 0, 0xc0]),
  'saturating conversion': func([1, 0x7c, 1, 0x7e], [0x20, 0, 0xfc, 6]),
  'several results': func([0, 2, 0x7f, 0x7f], [0x41, 1, 0x41, 2]),
  'bulk memory': func([0, 0], [0x41, 0, 0x41, 0, 0x41, 0, 0xfc, 0x0a, 0, 0], memory),
  'exported changing global': [...v, ...part(6, 1, 0x7f, 1, 0x41, 0, 0x0b), ...part(7, 1, 1, 0x67, 3, 0)],
  'reference types': func([1, 0x6f, 1, 0x6f], [0x20, 0]),
  'tail calls': func([0, 0], [0x12, 0]),
  'SIMD': func([0, 1, 0x7b], [0x41, 0, 0xfd, 0x0f]),
  'relaxed SIMD': func([3, 0x7b, 0x7b, 0x7b, 1, 0x7b], [0x20, 0, 0x20, 1, 0x20, 2, 0xfd, 0x85, 2]),
  'extended constants': [...v, ...part(6, 1, 0x7f, 0, 0x41, 1, 0x41, 2, 0x6a, 0x0b)],
  'several memories': [...v, ...part(5, 2, 0, 1, 0, 1)],
  'exceptions with exnref': func([0, 0], [0x1f, 0x40, 0, 0x0b]),
  'typed function references': func([1, 0x64, 0, 0], []),
  'garbage collection': [...v, ...part(1, 1, 0x5f, 1, 0x7f, 1)],
  '64-bit memory': [...v, ...part(5, 1, 4, 1)],
  'threads': func([0, 1, 0x7f], [0x41, 0, 0xfe, 0x10, 2, 0], part(5, 1, 3, 1, 1)),
};
export function probe(compiles) {
  const found = {};
  for (const [name, bytes] of Object.entries(features)) {
    try { found[name] = compiles(new Uint8Array(bytes)) === false ? 'no' : 'yes'; } catch (e) { found[name] = `no (${String(e.message ?? e).slice(0, 90)})`; }
  }
  return found;
}
