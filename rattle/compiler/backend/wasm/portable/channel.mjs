// Copyright 2026 d-rattle contributors
// SPDX-License-Identifier: Apache-2.0

// A host for programs that talk to it over descriptor 3, as those of rattle-cloudflare do: a write to 3 goes to
// `channel.write(bytes)`, and a read from 3 waits for `channel.read(most)`, a promise of at most that many bytes
// (none at the end). Meanwhile the program's stack is suspended (JSPI), so it only sees a read that blocks. It needs
// workerd 1.20250521.0 or later, or another runtime with `WebAssembly.Suspending`.
//
// `host.mjs`, which this takes nothing from, is what the proof's description of a host was written beside. This one
// differs in what `calls_system` does, which the proof takes from the host in any case.

if (typeof WebAssembly.Suspending !== 'function') {
  throw new Error('this runtime has no WebAssembly.Suspending (JSPI): workerd has it from 1.20250521.0');
}

const PAGE = 65536;
const EBADF = 9n, ENOSYS = 38n;
const REPORT = 4294967296n;

/** How the program ended other than by returning. `status` is there if it exited. */
export class Ending extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

/** The program's status. `module` is a `WebAssembly.Module`; `stdout` and `stderr` take the bytes written there. */
export async function start(module, { channel, stdin = new Uint8Array(0), stdout, stderr, memory: pages = { initial: 256, maximum: 65536 } }) {
  // Growing replaces the buffer, so no view outlives a call.
  const memory = new WebAssembly.Memory(pages);
  const bytes = (address, size) =>
    new Uint8Array(memory.buffer, Number(BigInt.asUintN(32, address)), Number(BigInt.asUintN(64, size)));
  let input = 0;

  const put = (address, chunk) => { bytes(address, BigInt(chunk.length)).set(chunk); return BigInt(chunk.length); };
  const read = (fd, address, size) => {
    const from = Number(BigInt.asUintN(32, fd)), most = Number(BigInt.asUintN(64, size));
    if (from === 0) {
      const chunk = stdin.subarray(input, input + most);
      input += chunk.length;
      return put(address, chunk);
    }
    if (from !== 3 || !channel) return -EBADF;
    return Promise.resolve(channel.read(most)).then((chunk) => {
      if (chunk.length > most) throw new Error('the channel gave more than it was asked for');
      return put(address, chunk);
    });
  };
  const write = (fd, address, size) => {
    const to = Number(BigInt.asUintN(32, fd)), chunk = bytes(address, size).slice();
    if (to === 1) stdout(chunk);
    else if (to === 2) stderr(chunk);
    else if (to === 3 && channel) channel.write(chunk);
    else return -EBADF;
    return size;
  };
  const time = (address, seconds, nanoseconds) => {
    const view = new DataView(memory.buffer), at = Number(BigInt.asUintN(32, address));
    view.setBigInt64(at, seconds, true);
    view.setBigInt64(at + 8, nanoseconds, true);
    return 0n;
  };
  // By their numbers in Linux on x86-64, as the backend passes them.
  const system = {
    0: read,
    1: write,
    35: (asked) => {
      const view = new DataView(memory.buffer), at = Number(BigInt.asUintN(32, asked));
      const milliseconds = Number(view.getBigInt64(at, true)) * 1000 + Number(view.getBigInt64(at + 8, true)) / 1e6;
      return new Promise((resolve) => { setTimeout(() => resolve(0n), milliseconds); });
    },
    228: (_clock, address) => {
      const now = Date.now();
      return time(address, BigInt(Math.floor(now / 1000)), BigInt(now % 1000) * 1000000n);
    },
    229: (_clock, address) => (address === 0n ? 0n : time(address, 0n, 1000000n)),
    231: (status) => { const own = Number(BigInt.asUintN(8, status)); throw new Ending(`exited ${own}`, own); },
    318: (address, size) => {
      const target = bytes(address, size);
      for (let at = 0; at < target.length; at += PAGE) crypto.getRandomValues(target.subarray(at, at + PAGE));
      return size;
    },
  };

  // The heap wants its segments aligned, and maps several times as much to get one that the host didn't align.
  const SEGMENT = 2 << 20;
  const mapped = (size) => {
    const end = memory.buffer.byteLength, start = size > SEGMENT / 2 ? Math.ceil(end / SEGMENT) * SEGMENT : end;
    try { memory.grow((start - end) / PAGE + Math.ceil(Number(size) / PAGE)); } catch { return 0n; }
    return BigInt(start);
  };
  const host = {
    m: memory,
    0: () => { throw new Ending('overflowed'); },
    1: () => { throw new Ending('panicked'); },
    2: new WebAssembly.Suspending((number, a, b, c, d, e, f) => {
      const asked = BigInt.asUintN(64, number);
      if (asked === REPORT) { stderr(bytes(a, b).slice()); return b; }
      return system[asked]?.(a, b, c, d, e, f) ?? -ENOSYS;
    }),
    3: mapped,
    4: () => 0n,
    5: (address, size, newSize) => {
      const moved = mapped(newSize);
      if (moved === 0n) return 0n;
      const kept = size < newSize ? size : newSize;
      bytes(moved, kept).set(bytes(address, kept));
      return moved;
    },
  };

  const { exports } = new WebAssembly.Instance(module, { host });
  const entry = Object.keys(exports).filter((name) => /^f[0-9]+$/.test(name)).length - 1;
  try {
    // The entry calls `main`, and then exits with its status.
    await WebAssembly.promising(exports[`f${entry}`])();
  } catch (error) {
    if (error instanceof Ending && error.status !== undefined) return error.status;
    throw error;
  }
  throw new Error('the entry returned');
}
