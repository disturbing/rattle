// The host that a compiled Rattle program needs: the same in Node, Workers and browsers.
//
// It gives the backend's six imports (WasmBackend.Bodies: overflow, panic, a system call, and
// mapping, unmapping and remapping pages) and the memory, and runs the module's last function, which
// calls `main` and exits with what it returns (WasmBackend.Program's `entry`). Its
// system calls are those of `rattle interpret`: read, write, report, exit_group, clock_gettime and
// nanosleep, with a clock that only sleeping moves, so that runs can be compared; and clock_getres, which
// gives 1 ns as Linux does on x86-64 (`tests/wasm/clocks`).

const stackBottom = 65536n;
const image = stackBottom + 1024n * 1024n;
const firstFrame = image - 16n;
const page = 65536;

class Stop extends Error {
  constructor(outcome) {
    super(outcome);
    this.outcome = outcome;
  }
}

// The calls that it knows, by their numbers in Linux on x86-64, as the backend passes them
// (WasmBackend.Bodies' `call_number`). `report` is the runtime's own, numbered past Linux's.
const numbers = { 0: 'read', 1: 'write', 4294967296: 'report', 231: 'exit_group', 228: 'clock_gettime', 229: 'clock_getres', 35: 'nanosleep' };
const nameOf = (number) => numbers[BigInt.asUintN(64, number)] ?? `number ${BigInt.asUintN(64, number)}`;

const errno = (code) => BigInt.asUintN(64, BigInt(-code));

// The limits of the memory that the module imports, from its import section, as pages.
function memoryLimits(bytes) {
  let at = 8;
  const u32 = () => {
    let n = 0, shift = 0, b;
    do { b = bytes[at++]; n += (b & 127) * 2 ** shift; shift += 7; } while (b & 128);
    return n;
  };
  const name = () => { const n = u32(); at += n; };
  while (at < bytes.length) {
    const id = bytes[at++], size = u32(), end = at + size;
    if (id === 2) {
      for (let count = u32(); count > 0; count--) {
        name(); name();
        const kind = bytes[at++];
        if (kind === 0) u32();
        else if (kind === 2) {
          const flags = bytes[at++], initial = u32();
          return { initial, maximum: flags & 1 ? u32() : undefined };
        } else throw new Error('an import that this host has not');
      }
    }
    at = end;
  }
  return null;
}

// `program` is the module's bytes, or the module itself where a host compiles none (Workers).
export async function run(program, { stdin = new Uint8Array(0) } = {}) {
  const compiled = program instanceof WebAssembly.Module;
  const bytes = compiled ? null : new Uint8Array(program);
  const out = [], err = [];
  let memory, input = 0, time = 0n;
  const view = () => new DataView(memory.buffer);
  const slice = (address, size) => new Uint8Array(memory.buffer, Number(address), Number(size));

  const calls = {
    read(fd, buffer, size) {
      if (fd !== 0n) return errno(9);
      const n = Math.min(Number(size), stdin.length - input);
      slice(buffer, n).set(stdin.subarray(input, input + n));
      input += n;
      return BigInt(n);
    },
    write(fd, buffer, size) {
      if (fd !== 1n && fd !== 2n) return errno(9);
      (fd === 1n ? out : err).push(slice(buffer, size).slice());
      return size;
    },
    report(text, size) {
      err.push(slice(text, size).slice());
      return size;
    },
    exit_group(status) {
      throw new Stop(`exited ${Number(status & 255n)}`);
    },
    clock_gettime(_clock, buffer) {
      view().setBigUint64(Number(buffer), time / 1000000000n, true);
      view().setBigUint64(Number(buffer) + 8, time % 1000000000n, true);
      return 0n;
    },
    clock_getres(_clock, buffer) {
      if (buffer !== 0n) {
        view().setBigUint64(Number(buffer), 0n, true);
        view().setBigUint64(Number(buffer) + 8, 1n, true);
      }
      return 0n;
    },
    nanosleep(asked, _left) {
      time += view().getBigUint64(Number(asked), true) * 1000000000n + view().getBigUint64(Number(asked) + 8, true);
      return 0n;
    },
  };

  const grow = (size) => {
    const pages = Math.ceil(Number(size) / page);
    const old = memory.grow(pages);
    return BigInt(old * page);
  };

  const host = {
    0: () => { throw new Stop('overflowed'); },
    1: () => { throw new Stop('panicked'); },
    2: (number, a, b, c, d, e, f) => {
      const call = calls[nameOf(number)];
      if (!call) throw new Stop(`lacks the system call ${nameOf(number)}`);
      return call(a, b, c, d, e, f);
    },
    3: (size) => {
      try { return grow(size); } catch { return 0n; }
    },
    4: (_address, _size) => 0n,
    5: (address, size, newSize) => {
      let moved;
      try { moved = grow(newSize); } catch { return 0n; }
      slice(moved, Math.min(Number(size), Number(newSize))).set(slice(address, Math.min(Number(size), Number(newSize))));
      return moved;
    },
  };

  // Without the bytes, 16 MiB is the least that it gives, as host.wat does.
  const limits = compiled ? { initial: 256, maximum: 65536 } : memoryLimits(bytes);
  if (limits) host.m = memory = new WebAssembly.Memory(limits);
  const made = await WebAssembly.instantiate(compiled ? program : bytes, { host });
  const instance = compiled ? made : made.instance;
  memory = instance.exports.m;
  const last = Math.max(...Object.keys(instance.exports).filter((k) => /^f[0-9]+$/.test(k)).map((k) => +k.slice(1)));
  let outcome;
  try {
    if (limits) {
      instance.exports[`f${last}`]();
      outcome = 'returned from the entry';
    } else {
      const result = instance.exports.f0(firstFrame, firstFrame);
      outcome = `returned ${Number(BigInt.asUintN(8, result))}`;
    }
  } catch (e) {
    if (e instanceof Stop && globalThis.process?.env?.TRACE) console.error(e.stack);
    if (e instanceof Stop) outcome = e.outcome;
    else if (e instanceof WebAssembly.RuntimeError) outcome = `trapped: ${e.message}`;
    else throw e;
  }
  const join = (parts) => {
    const all = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
    let at = 0;
    for (const p of parts) { all.set(p, at); at += p.length; }
    return all;
  };
  return { outcome, stdout: join(out), stderr: join(err) };
}
