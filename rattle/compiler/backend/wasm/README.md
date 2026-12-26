# rattle-wasm

A WebAssembly backend for [Rattle](https://github.com/anthropics/rattle), with a proof. It compiles a
whole Rattle program, from Rattle's MIR, to one `.wasm` file that runs in Node, Wasmtime, `workerd`
(the Cloudflare Workers runtime) and Chrome. Its theorem says that the module keeps the claim that
Rattle verified of the program, given a host that keeps a stated contract.

This is a personal research project. It builds on Rattle, an open-source project, and is unofficial:
it is not affiliated with or endorsed by Anthropic or the Rattle project. Rattle itself is a research
preview. Much of this was written with an AI assistant, and it has had no outside review. Don't rely on
it for anything that matters.

**Documentation:** [`Wasm`](https://by77er.github.io/rattle-doc/rattle_wasm/0.1.0/Wasm/) · [`WasmCompiler`](https://by77er.github.io/rattle-doc/rattle_wasm/0.1.0/WasmCompiler/) · [`WasmProcessor`](https://by77er.github.io/rattle-doc/rattle_wasm/0.1.0/WasmProcessor/) · [`WasmBackend`](https://by77er.github.io/rattle-doc/rattle_wasm/0.1.0/WasmBackend/), made by [rattle-doc](https://github.com/by77er/rattle-doc): its AnTT specs, read from the sources.

## What is here

| Folder | What it holds |
|---|---|
| `model/` | WebAssembly in AnTT: syntax, a step relation, an interpreter proved to follow it, a validity check and an encoder. It covers WebAssembly 1.0 with sign extension, saturating conversion, bulk memory, multiple results and mutable exported globals. |
| `compiler/` | The first experiment: a small compiler from MIR without calls, with its theorem (`Correct.body_follows`). |
| `codegen/`, `input/`, `tests/` | By d-rattle: the same backend in Rattle, for `rattle build`, and its comparison with `backend/`. |
| `theory/` | By d-rattle: the definitions of `backend/`, without its proofs, as a crate, so that `codegen/`'s contracts can name them. Its modules are written from `backend/` during the build, so git has them once. |
| `backend/` | The backend for whole programs. `Words` and `Bodies` follow Rattle's bootstrap backend, `Program` lays out the module, and `Proof/` is its proof. |
| `processor/` | WebAssembly as an instance of Rattle's `Processor` interface. Only the types are checked. |
| `portable/` | The hosts that run a compiled program: `host.mjs` for JavaScript and `host.wat` for Wasmtime's WASI. `runtimes.sh` runs a module in one runtime. |
| `tools/` | The build (`wasm.sh`), the reference build (`reference.sh`), the comparison (`compare.sh`), and scripts that plant errors to check that the proof refuses them. `tools/listing/` is a copy of Rattle's `listing` tool with two added steps. |
| `test/`, `tests/wasm/` | Tests of the model against V8 and the official test suite, and the programs that the comparison runs. |
| `bench/` | Six benchmarks in plain Rattle, proved never to panic (`bench/NAME/`), against Rust (`bench/rust/`), with results in `bench/RESULTS.md`. The retired Rust-dialect versions are in `bench/legacy/`. |

## `rattle build --target wasm32`

*Modified by d-rattle: this section is new. The rest of this file is by77er's.*

`rattle build --unproved --target wasm32` needs none of the tools below, only the compiler. It uses `codegen/`, a
counterpart in Rattle of `backend/` that is meant to give the same bytes. `tests/` compares them, and `PROOF.md` lists
what is left to prove. The host is `portable/run.mjs`, or `portable/channel.mjs` for Workers.

The compiled library is kept between builds in `$RATTLE_CACHE`, or else in `$XDG_CACHE_HOME/rattle` or
`$HOME/.cache/rattle`. An entry is found by the compiler, the library's sources and the options that made it, and is
checked before use. `RATTLE_CACHE=` (empty) keeps nothing. Nothing is ever removed, so delete the folder when it is large.

With `--incremental` or `--watch` it keeps running. An edit remakes only the MIR of the crates that it reaches, and compiles
only the functions that have changed, or whose types have. The module has the bytes of a fresh build, which
`tests/incremental.py COMPILER` checks after each of many random edits. A session takes the library as it was at its start. `-O3` takes neither option. [`SERVE.md`](SERVE.md) has
`--serve`, for a host that drives the builds itself.

`--wasm-names` adds a `name` section after the module, with the functions' names for profilers and stack traces. The rest
of the module stays the same, byte for byte. A generic function's instances all have its one name.

### Floats

`mul_add`, and `sin`, `cos`, `exp`, `ln`, `powf` and the other elementary functions built on it, give the same bits as on every
other target. WebAssembly has no fused multiply-add with one defined result, so `library/core/src/num/fused.wasm32.rt` does it
in software. That is exact but not proved, and makes these functions 5 to 30 times slower than native ones.

Those of `f32` don't need it for nearly every input, so they are much faster. There, `a * b + c` is rounded twice in the
first estimate, and nothing proves that the result stays the same. For the 21 functions of one `f32`, **every input was
compared** with the exact ones: `tests/native/every_f32.sh` does it natively in 16 minutes, for whoever changes them.
`powf` and `atan2` have two arguments, so only samples of them were compared.
`tests/native/elementary.rt` prints hashes of their results, to compare a module with a native program.
### A library module

`--wasm-library` makes a module without `main`, for a host that calls its functions: a game engine or a page, for
example. It is a mode of this command only. Nothing in `backend/` is like it, and no proof or comparison covers what it
adds: `codegen/src/library.rt` says what that is. The code of the functions comes from the same code generator.

```rattle
#![dialect(Rust)]

#[unsafe(no_mangle)]
pub extern "C" fn step(frame: &mut [u64], control: u64) -> u64 { .. }
```

```sh
rattle build --unproved --target wasm32 -O3 --wasm-library --wasm-frame 65536 --wasm-memory 262144 ..
```

**Exports.** Each function of the crate being built that has `#[unsafe(no_mangle)]` or `#[unsafe(export_name = "..")]` is
exported under that name. Those of other crates aren't. The module also exports `memory`, and `frame` if it has a frame, so
no function can have these names. Only what the exports reach is in the module.

| Parameter | In WebAssembly |
|---|---|
| `u64`, `i64`, `usize`, `isize`, a raw pointer | one `i64` |
| `u32`, `i32` and smaller integers, `bool` | one `i32` |
| `f32`, `f64` | the same |
| `&[T]` or `&mut [T]`, with `T` a number of at most 8 bytes | two `i64`: the address, and how many elements |

A result is one number or `bool`, in the same way, or nothing. A smaller integer comes back extended to 32 bits as its type
says. Anything else is refused, with the name of the export.

**Memory.** The module has its own, and its size never changes. From the low end: 1 KiB that nothing uses, the stack, the
constants and statics, the frame, and the rest for the heap.

| Option | Default | |
|---|---|---|
| `--stack-size BYTES` | 65,536 | A multiple of 16, at least 1,024. A game wants 16,384 or more, for its panics |
| `--wasm-frame BYTES` | 0 | Room for all slices that the host passes at one time. It takes nothing in the file |
| `--wasm-memory BYTES` | the least that fits | A multiple of 65,536. What is left is the heap's |

The host writes its slices into the frame, whose address is the constant global `frame`, a multiple of 16. The address can be
another in each build. Every call checks each slice: that it is in the frame, on a multiple of its elements' size, and
that one that the function may change overlaps no other. If not, the call ends in a panic. An empty slice may have any
address.

No global changes, so a call leaves nothing behind but the memory. A host that puts all memory outside of the frame back
to what it was after loading makes each call start afresh, with first statics and an empty heap.

**NaNs.** WebAssembly lets each engine choose the bits of a NaN that arithmetic makes. `--wasm-canonical-nans` gives each the
canonical bits, by six more instructions after each operation whose NaN could be seen. In a test that does little but
arithmetic on floats, that was a fifth more instructions and about a tenth more time. A copy or a change of sign keeps the bits that it gets.
There is never a fused multiply-add: `mul_add` is computed in software (Floats, above).

**Panics.** The only import is `"rattle" "panic" (address: i32, bytes: i32)`. It gets the text that a program prints, in UTF-8,
at most 1,024 bytes: `panicked at src/step.rt:12:9:`, a new line and the message. It must not return normally: if it does, the
module stops with `unreachable`. To make a text takes up to about 10 KB of the
stack, so with less a bad index can say that the stack is full. A full stack, a full memory and a wrong slice give a text without a place. After any of these the host should make a new instance.

**What the module can't do.** A program that can reach a system call from an export is refused: printing, the clock, files,
random numbers and threads. The error names the function, the system call and the calls that lead there. Panic hooks
don't exist: `set_hook` panics.

**The table.** A module has a table only if some function in it calls through a pointer: a `dyn` or a `fn` value.
Ordinary closures need none. It isn't exported, never changes, and has at most 4,096 entries.

**The heap** is a small one, `library/heap/src/lib.wasm32-library.rt`, which takes the place of the usual one and isn't proved.
A crate can't choose another with `#[global_allocator]`.

`tests/library.mjs COMPILER WORK` tests all this in Node: the crates of `tests/library` as library modules and as programs that
call the same functions, whose answers and panics' texts have to be the same, and an edit in a running `--incremental` build.

### Write programs for it in the Rust dialect

No build for this target checks a proof. In Rattle's own dialect, overflow and an index that is out of bounds are
undefined then: the program can go on with a wrong number or write over other memory, without a message. So start each crate
with `#![dialect(Rust)]`, which makes both panic, or prove the program for another target first.

### What it can't compile

A program that can reach one of these is refused, with the name of the function. Nothing is compiled to a silent trap.
"AnTT" means that `backend/` can't compile it either: for one program of each kind, both gave the same bytes, with the
same functions left out. "Ours" means that only this command refuses it. The first rows are those that an ordinary
program is most likely to meet. That order is a judgement, not a count.

| What | For example | Where |
|---|---|---|
| Printing through `dyn Display` or `dyn Error` | `Box<dyn Error>` anywhere, even if only `{:?}` prints it. `dyn Debug` works | AnTT |
| Threads | `thread::spawn`. `backend/` compiles it, and the start fails as the program runs | Ours |
| 128-bit integers to floats | `n as f64` for `u128` and `i128`. Floats to 128 bits work | AnTT |
| Vectors of floats | `f32x4` sums, `sqrt`, `reduce_sum`. Conversion from integers works | AnTT |
| Reducing or reordering vectors | `reduce_sum`, `reduce_max`, `simd_swizzle!`, `swizzle_dyn`, `interleave`, `rotate_elements_left` | AnTT |
| Other generic methods of a `dyn` trait, and tables that a program builds as it runs | `trait A { fn f<T>(&self, x: T); }` through `&dyn A` | AnTT |
| `extern "C"` functions as values | `let g: extern "C" fn(u32) -> u32 = f;`. `backend/` compiles it to stop when it is called | Ours |
| Generic recursion with ever larger types | `f::<T>` calls `f::<(T, T)>` | AnTT, by its code: too large to compare |

A program can also meet these limits as it runs. It then ends with a message:

- The stack has 1 MiB, against 8 MiB on Linux: a function that calls itself 10,000 times overflowed it. At `-O3` the
  JavaScript engine's own stack can end first (`RangeError`).
- The host answers only the system calls that it has. `run.mjs` has a clock that moves only when the program sleeps, and
  neither host has files, arguments, an environment or sockets.

This comes from 333 small programs, each built with this command without and with `-O3` and run in Node, against Rattle's
interpreter: 258 gave the same output and 70 were refused as above. Three aren't Rattle that the front end takes. Of the last two,
one overflowed the stack and one asked for the date, which `run.mjs` starts at 0. They cover the integer, float, cast, atomic and
vector operations and common library types, one or a few values each, so an operation that works here can still be wrong
for other values.

## Building and checking

You need Linux on x86-64, Node 24, Python 3, and Rattle at commit `3237c1496`, built as its README says,
in `../ext/rattle/rattle` beside this repository (or set `RATTLE` to its path, and `ANTT` to an `antt`
executable). This repository only reads the checkout. These go in `ext/`, which git ignores:

- `ext/wabt/wabt-1.0.42`, `ext/wasmtime/wasmtime-v52.0.0-x86_64-linux` and, for the official tests,
  `ext/testsuite` ([WebAssembly/testsuite](https://github.com/WebAssembly/testsuite) at `8e2554a5`).
- `ext/lib/CRATE` and `ext/mir`: Rattle's standard library crates as its build writes them, and their
  MIR, for `tools/reference.sh`. These are made by hand from the checkout for now.
- `ext/tools/listing`, which `tools/listing/build.sh` builds.

`portable/runtimes.sh` also uses `workerd` (set `WORKERD` to it) and the Chrome for Testing headless
shell that Playwright downloads, never a user's own browser.

| Command | What it does |
|---|---|
| `./check.sh LIBRARY [FILE]` | Checks `model`, `compiler`, `processor` or `backend` with AnTT. `LIMIT` is the time limit in seconds (100 by default; the backend needs more when the cache is cold). |
| `./check-cold.sh` | Checks `model`, `compiler` and `processor` without the cache. |
| `tools/reference.sh NAME FILE < INPUT` | Builds a one-file program with Rattle's own x86-64 backend, and runs it and Rattle's MIR interpreter on `INPUT`. |
| `tools/wasm.sh NAME FILE` | Compiles the program to `out/wasm/NAME/NAME.wasm`. A build takes about half a minute and 1 GB (`JOBS` and `JOB_MEMORY` set the threads and the limit). It also checks the build's `AreIndices` by computing. |
| `OPTIMIZE=1 tools/wasm.sh …` | Runs Rattle's MIR optimizer over the whole program first. |
| `tools/compare.sh NAME` | Runs the module in Node, Wasmtime, `workerd` and Chrome (`RUNTIMES` picks), and checks that the output and the ending are those of the x86-64 executable. |
| `tools/plant-*.sh` | Plants errors in the backend, one at a time, and checks that the proof refuses each. |
| `test/differential.sh JOBS MODULES`, `test/mutants.sh`, `test/official.sh JOBS` | Compare the model with V8 on random programs, plant errors in the model, and run the official test suite in the model. |

## What is proved

For a program that Rattle's verifier accepts for x86-64, with Linux's system calls and loader, the
module that the backend builds keeps the program's claim (`backend/src/Proof/PlatformClaim.antt`):

```
pub module_meets_claim {κ μ} :
    {limits : CompilationConfig} {crates : List CrateCode} {it : Indices} {main : FunctionId}
    {claim : Inputs → Claim {κ, μ}}
    → IsVerified x86_64 limits linux_calls linux_loader crates main claim
    → (layout : Layout) (m : Module) (is_module : module_of (source_of limits it main) layout ≡ some m)
    → AreIndices limits crates it main layout.statics
    → (h : Host) → HostContract h (S.setting (source_of limits it main) layout m is_module h refl)
    → (fuel : ℕ)
    → WasmKeeps (source_of limits it main) layout m is_module h refl (claim no_inputs)
        (S.runs (source_of limits it main) layout m is_module h refl fuel)
```

In words: for any amount of fuel, a run of the module's entry in the model either runs out of fuel,
having done only what MIR may, or ends with a status and a list of requests and replies that keep the
claim. It hasn't crashed, it panics only where the claim allows, `always` and `ensures` hold, and it asks
only for what `main`'s limit allows. The requests and replies are those that the host saw.

For optimized builds (`OPTIMIZE=1`), `backend/src/Proof/PlatformOptimized.antt` carries the claim
verified of the crates as written over to the module built from the optimized crates. The build then
sinks panics' values into the branches that read them (`WasmBackend.Sinking`) and drops the tests that
earlier tests decide (`WasmBackend.Checks`), computing both itself, and both are proved passes:

```
pub module_meets_claim_checked {κ μ} :
    {limits : CompilationConfig} {old new : List CrateCode} {it : Indices} {main : FunctionId}
    {claim : Inputs → Claim {κ, μ}}
    → IsVerified x86_64 limits linux_calls linux_loader old main claim
    → ArePassed main (link x86_64 limits linux_calls old) (link x86_64 limits linux_calls new)
    → (layout : Layout) (m : Module)
      (is_module : module_of (Ix.source_of limits (checked_indices (sunk_indices it)) main) layout ≡ some m)
    → AreIndices limits new it main layout.statics
    → (h : Host)
    → HostContract h
        (S.setting (Ix.source_of limits (checked_indices (sunk_indices it)) main) layout m is_module h
          refl)
    → (fuel : ℕ)
    → WasmKeepsSoFar (Ix.source_of limits (checked_indices (sunk_indices it)) main) layout m is_module
        h refl (claim no_inputs)
        (S.runs (Ix.source_of limits (checked_indices (sunk_indices it)) main) layout m is_module h refl
          fuel)
```

A run that ends keeps the claim as above. Of a run that runs out of fuel, what MIR's run had done so
far keeps `always` and the limit, under a double negation if MIR's run hadn't halted.

*(Added by d-rattle:)* A `Layout` is a hint, and any will do. Besides the order of the functions and data, it says for
each function what to keep in WebAssembly locals, and whether the function is a stub, which only overflows
(`Choice` in `Bodies.antt`; with none given, the backend chooses). `compiled_with` checks the homes as it compiles, and the
proof takes any that pass. So a false hint gives slower code, a stub or no module, but none that breaks the claim.
The theorem doesn't say which functions are stubs: `tools/stubs.py`, or `rattle build` itself, refuses a program that reaches one.

The proof has no holes and no axioms. As in Rattle, a run may stop with a stack overflow at any call,
which every claim allows, so you still need to run a program to know that it makes progress.

## What is trusted

- **The host's contract** (`HostContract` in `backend/src/Proof/Host.antt`), clause by clause:
  - `maps`: a mapping gives fresh, zeroed pages past all earlier memory and below 2^32, or gives 0 and
    changes nothing.
  - `unmaps`: unmapping gives 0 and changes nothing.
  - `remaps`: a remapping moves the bytes to fresh pages whose tail is zero, or gives 0 and changes
    nothing.
  - `stops`: the overflow and panic calls are never answered, so the program ends.
  - `exit_ends`: the entry's request to exit, once `main` has returned, gets no reply.
  - `calls_system`: a system call, by its Linux number and six words, is answered as the program's row
    for it allows, with a result that fits a signed word and replies that fit their buffers.

  A host that refuses everything meets it under conditions (`refusing_meets`). This host maps nothing,
  unmaps nothing, never answers an overflow, a panic or a call that exits, and answers each other system
  call with one error, writing nothing. The conditions: the error fits a signed word; by their numbers,
  the calls that it never answers are exactly those whose rows in the program's table exit, and
  `exit_group` is among them; and the row of each other call allows the error, whatever came before.
  Nothing here proves these conditions for Linux's table. The hosts in `portable/` are written to meet
  the contract, but nothing proves that they do.

  *(Modified by d-rattle: the paragraph above differs from the source, by77er/rattle-wasm at 3964cfd04,
  which says that such a host provably meets the contract, without the conditions.)*
- **A new memory is zero.** The model makes the module's memory all zeros and then writes the module's data
  (`Wasm.Observed.initial`), as WebAssembly does for a memory that it makes. The host makes this one, so the
  host must give a new memory, or one that it has set back to zeros. The backend leaves long runs of zeros
  out of the data (`Program.pieces_of`, proved in `Proof/Pieces.antt`), so a host that gave a used memory
  would also break the program's statics. `test/zeroed.mjs` tests this of `portable/host.mjs` in Node and
  `workerd`; nothing proves it. *(Added by d-rattle.)*
- **`AreIndices`**: the build's indices are the crates', with the statics that Linux's loader adds.
  Every build checks this by computing (`Checked.are_indices`), so in practice it isn't trusted.
- **No arguments and no environment**: the host gives none, so the claim is the one for `no_inputs`.
- **The crates**: `IsVerified` is a premise. The build doesn't run Rattle's verifier, and the quoting of
  the program's MIR into AnTT (the copy of `listing`, and Rattle's `quote.awk`) is trusted.
- **The optimizer's postconditions**, for `OPTIMIZE=1` only: `ArePassed` (Rattle's rewrite, recursion,
  statics and pruning passes, run by `listing optimize`) rests on `IsRewrite` and `Applies`, which
  Rattle's verified optimizer and `apply` ensure, and on the unverified glue in
  `tools/listing/optimize.rt` that calls them. They aren't checked again here, as Rattle's own `-O3`
  build trusts them. Our own two passes after them, sinking panic locations (`Sinking`) and dropping
  checks that earlier checks decide (`Checks`), are computed in AnTT during the build and proved, so
  they add nothing to this list.
- **The encoding**: the theorem is about the module as a syntax tree. Its numbers are written as
  shortest LEB128, with a proved decoder (`Wasm.Leb`), and a function's locals in runs of one type, proved to
  declare the same locals in the same order (`runs_declare` in `Wasm.Encoder`). The rest of the encoding, and `tools/bytes.py`,
  which writes the bytes to a file, are trusted.
- **AnTT's checker**, and what Rattle trusts for its x86-64 claim on the way to MIR, such as its front
  end (see Rattle's threat model).
- **The engine**: the guarantee ends at the module. Node, Wasmtime, `workerd` and browsers are trusted to
  run WebAssembly as its specification says, and the model in `model/` to say what the specification
  says. The model passes 27,920 assertions of the official test suite (from 94 of its 259 files; the rest
  use features that it leaves out), and agrees with V8 on random programs. `test/official.mjs` also
  reads back what the encoder writes for the 1,063 modules of those files, and each says what the model was
  given. Node's engine runs those bytes and agrees with the suite on 22,731 assertions. *(Added by d-rattle.)*

## What is not claimed

- **Termination.** Rattle's x86-64 theorem is about fair runs: a verified program terminates if `main`
  is total, no thread is starved and Linux answers the runtime's calls. Here, a run that runs out of fuel
  has only done what MIR may so far. That a program whose MIR ends also ends here, given enough fuel, is
  a known gap, and isn't proved.
- **Pruned builds.** `PRUNE=1` keeps only the items that `main` reaches, for a smaller module. The
  theorem is then about the pruned crates, which nothing verifies. It is off by default.
- **Threads.** The module runs one thread: a spawn is refused, a wait may end at once and a wake finds
  no one, as MIR allows. Programs that need a second thread won't work.
- **Casts between 128-bit integers and floats.** The backend refuses a program that has one. The integers
  of 8 to 64 bits are covered. *(Added by d-rattle, with the proof in `Proof/Casts.antt`.)*
- **Some operations on floats.** The backend refuses a program whose MIR has `rem`, `min`, `max`, `minimum`,
  `maximum`, `mul_add`, `is_nan` or `canonical` on floats. `sqrt`, `floor`, `ceil`, `trunc`, `round`,
  `round_ties_even`, `fract`, `copysign`, negation and `abs` are covered. *(Added by d-rattle, with the proofs in
  `Proof/FloatUnary.antt` and `Proof/FloatOps.antt`.)*
- **What `tools/wasm.sh` finds.** Its survey (`RattleMini.Survey`) asks Rattle's bootstrap x86-64 backend, not
  this one, whether a function has code. That backend has none for casts between integers and floats, `sqrt`,
  whole numbers or `copysign`. So the functions that such a function calls may be left out, and then it gets no
  code here either. The script stops with that function's name. *(Added by d-rattle.)*
- Time, memory use and side channels, as in Rattle.

## Testing

Eight programs in `tests/wasm` (fib, shapes, dispatch, failing, collections, numbers, widening and
clocks) are written in plain Rattle, each a crate `tests/wasm/NAME` with its `main.rt` and `proofs/`,
and verified by the stock compiler. `tools/verified-tests.sh` verifies them, takes the MIR that each
verdict verified, and compiles that, plain and with `OPTIMIZE=1`. Each gives the same output and the
same ending in Rattle's x86-64 executable and in Node, Wasmtime, `workerd` and Chrome, an abort and
128-bit arithmetic included. All but `clocks` also match Rattle's interpreter, which has no
`clock_getres`. `clocks` calls two system calls whose names share their first eight bytes, which once
were all that the host saw of a name. A program that can't be written in plain Rattle would keep its
Rust-dialect form in `tests/wasm/legacy`; none needs to.

Errors planted in the backend's code are refused by the proof: of 46 in the word, byte-loop, statement,
call, storage and link code of v0.1.0, the statement-level proofs refused 45, and the full check the last.
(Much of the code for frames and calls is new since; its errors haven't all been planted again.) So are
errors planted in each clause of the host's contract. Of 24 errors planted in the model, random programs
catch 20 and the official test suite the other four.

*(Added by d-rattle:)* `tools/plant-casts.sh` plants twelve errors in the casts between integers and
floats, in signedness, rounding, saturation and widths. The proof refuses each. `tools/plant-floats.sh` plants
twenty-three in the square root, the whole numbers, the sign, `copy_sign` and constants, with a control that has none.
`tools/plant-pieces.sh` does the same with ten errors in how the data is cut into pieces.
`tools/plant-fill.sh` does so with ten in the copies that fill an array, and `tools/plant-tests.sh` with twelve in
the tests that take a comparison.
`tools/plant-narrow.sh` does so with seven in how an operand of fewer than 8 bytes is read, and `tools/plant-masks.sh` with nine
in when a store leaves out its mask. `tools/plant-runs.sh` does so with eight in the runs that declare a function's locals,
and `tools/plant-choices.sh` with seven in what makes any choice of homes or stubs safe. `tests/choices.py` gives false
choices to the backend as it is, and runs what comes out.

## Speed

From `bench/RESULTS.md`: six compute-bound programs in plain Rattle, whose helpers Rattle's verifier
proves never to panic and whose arithmetic it proves free of overflow, so it compiles to bare instructions.
Each is built from the MIR that the verdict verified, with `OPTIMIZE=1`, and timed against the same program
in Rust release (`opt-level=3`, LTO, Binaryen's `wasm-opt -O3`). Wall time of the whole process at
v0.1.5, the best of 7 runs that took turns, in seconds:

| | Rust release, Wasmtime | **ours, Wasmtime** | ours / Rust | Rust release, Node | **ours, Node** | ours / Rust |
|---|---|---|---|---|---|---|
| collatz | 0.699 | **0.793** | 1.13× | 1.285 | **1.077** | 0.84× |
| fib | 0.578 | **0.602** | 1.04× | 0.352 | **0.663** | 1.88× |
| sieve | 0.440 | **0.584** | 1.33× | 1.037 | **0.606** | 0.58× |
| sort | 0.599 | **0.725** | 1.21× | 0.637 | **0.916** | 1.44× |
| mandel | 0.510 | **0.577** | 1.13× | 0.696 | **0.995** | 1.43× |
| trees | 0.455 | **0.508** | 1.12× | 0.468 | **0.560** | 1.20× |

- Ours takes 1.0 to 1.3 times as long as Rust release in Wasmtime, and 0.6 to 1.9 times in Node. The PC
  was in use, so differences of a few percent are noise.
- What is proved is that they don't panic or overflow, and that the module keeps the claim that Rattle
  verified; that the output is right is checked by running them in x86-64, Node, Wasmtime, workerd and
  Chrome, not proved.
- `bench/RESULTS.md` says where the rest of the gap is, and has the earlier versions' numbers.

## Versioning

Releases follow [semantic versioning](https://semver.org), with a tag `vX.Y.Z` for each. While the
version is 0.x, a minor release (0.1 → 0.2) may break what uses it, and a patch release (0.1.0 → 0.1.1)
only fixes. The public API is: how `tools/wasm.sh` is run, the imports that a host must give
(`portable/host.mjs`, `portable/host.wat`) with the host contract (`HostContract`), and the statement of
the theorem (`module_meets_claim`, and `module_meets_claim_checked` for `OPTIMIZE=1`). Everything else,
the proof's lemmas included, may change in any release.

## Licence

Apache-2.0, as Rattle; see `LICENSE`. `NOTICE` lists each part copied or adapted from Rattle and
elsewhere, with its source and licence. The tools that the tests download, such as wabt, Wasmtime and the
official test suite, are not in this repository.
