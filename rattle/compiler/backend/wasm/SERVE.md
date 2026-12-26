<!-- Copyright 2026 d-rattle contributors -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# `rattle build --serve`

A build process that a host starts and drives, such as an editor or a program that reloads its own modules as they
change. It is for `--target wasm32`, for programs and for library modules. As with every build for that target, no theorem
covers what it writes. This is version 1 of the protocol.

## Start

```
rattle build --serve --unproved --target wasm32 --cache FOLDER --cache-limit 5368709120 --threads 8 \
  --library-crates core,os,... core=PATH ... engine=/path/engine/lib.rt,core,os,...
```

The command line has what stays the same all day: the target, the library, the cache folder and the options. It can also
name crates of the host's own that change rarely, such as `engine` here, each from a folder of its own. They are read
once, at the start, and kept until the process ends. A request can use them by name. To change one, start a new process.

The host writes requests to stdin and reads answers from stdout, one JSON object (UTF-8, no line break inside) a line.
stdout has nothing else; notes for people go to stderr. The process ends with status 0 when stdin closes, and stops a
build that still runs. It writes only in FOLDER and at the output that a request names.

First line, before any request:

```json
{"protocol":1,"compiler":"rattle 3cc1b430feed02bf",
 "fields":["id","do","sources","output","level","kind","main","crates","after","module","checks","callers"],"ready":true}
```

`fields` has each field that a request to build may have. So a host can work with an older and a newer compiler, and leave
out what this one doesn't know. If `fields` is missing, the compiler is older than it, and may not know `callers`. The
fields inside `module` and `crates` aren't in it.

## Build

```json
{"id":7,"do":"build","sources":"/tmp/snap/7","output":"/tmp/app.wasm","level":"dev","kind":"library",
 "main":"app","module":{"stack":1048576,"frame":65536,"memory":67108864,"canonical_nans":true},
 "crates":[{"name":"constants","root":"constants/lib.rt","uses":[]},
           {"name":"app","root":"app/lib.rt","uses":["constants"]}]}
```

- `id`: a number of the host's choice, higher than any before.
- `sources`: this request's folder. It must not change until the answer. All other source paths are relative to it, and it
  is in no message and not in the module. So the same files in another folder give the same bytes, and count as unchanged.
- `main`: the crate that the module is made of.
- `crates`: the host's own, each after those that it uses. Each can use the library too, and the crates from the start.
- `module`: only for a library module, and it may differ from build to build. All sizes are in bytes:
  - `stack`: a multiple of 16, at least 1024. 65536 if it is left out. (`--stack-size`)
  - `frame`: room for the slices that the host passes. 0 if left out, and then the module has no frame. (`--wasm-frame`)
  - `memory`: the whole memory, a multiple of 65536. The least that fits if left out. (`--wasm-memory`)
  - `canonical_nans`: whether each NaN is made canonical. `true` if left out. (`--wasm-canonical-nans`)
- `kind`: `program` has a `main`; `library` exports functions.
- `level`: `dev` or `o3`. The answer repeats it. With `canonical_nans`, both levels are to compute equal results.
- `checks`: the crates whose overflow, bad index and division by zero panic with their place, whatever their dialect, or
  `["all"]` for each crate but the library's. None if left out. Another list starts the session's crates over. (`--checks`)
- `callers`: the crates whose panics say first which line called into them, in the same form. `all` leaves out files in
  `dialect(Rust)`, and a crate's name has those too, so `["all","helpers"]` can be of use. Don't name the crate whose lines
  you want to see: its panics would say what calls it instead. Another list starts the session's crates over. (`--callers`)
- `after`: `true` to wait for the build that runs instead of cancelling it (see Cancel).

A field that this version doesn't know is refused by its name, also inside `module` and `crates`. So a newer host notices
an older compiler, if it hasn't looked at `fields`.

Every file is read again and compared by content. Nothing goes by times or paths.

```json
{"id":7,"result":"ok","level":"dev","output":"/tmp/app.wasm","sha256":"9f2c...","bytes":2438316,"unchanged":false,
 "exports":[{"name":"update","parameters":[{"type":"f32"},{"slice":{"element_bytes":4,"mutable":true}}],"result":"i32"}],
 "frame":{"address":1114112,"bytes":65536},"pages":1024,
 "errors":[],"error_count":0,"warnings":[],"milliseconds":{"read":4,"check":31,"compile":12,"write":1,"all":48}}
```

- `exports`: the functions that the module exports. A type is `i32`, `i64`, `f32` or `f64`. A slice is one entry here, but
  two `i64` in WebAssembly. A function without a result has `"result":null`.
- `frame`: where the host puts what it passes in slices. **Its address can change with any edit,** since the constants come
  before it, so take it from each answer. `null` if the module has none.
- `pages`: the memory's size in pages of 64 KiB, which is both its least and its most.
- A library module has one import, the function `rattle` `panic`: the address and the length, both `i32`, of a text in
  UTF-8. The host must not return from it normally.
- For a `program`, `exports`, `frame` and `pages` are left out.

`unchanged` says that the bytes are those of the last `ok` answer for this output. The file is there either way. It is
written beside the output and then renamed, so a reader sees the old module or the new one, never a part.

## Errors in the sources

```json
{"id":8,"result":"failed","level":"dev","error_count":2,"warnings":[],
 "errors":[{"code":"type","text":"expected `u8`, found `&str`","file":"app/ship.rt",
            "line":12,"column":25,"end_line":12,"end_column":28,"macros":[]},
           {"code":"build","text":"the program reaches functions that `--target wasm32` can't compile yet: ...",
            "file":null}]}
```

- Lines and columns count from 1. A column counts UTF-8 bytes. The end is just past the last byte. **The compiler's own
  text messages, and the text of a panic, count characters instead,** so on a line with other letters than ASCII the two
  can differ.
- `code` is one of `syntax`, `resolve`, `type`, `trait`, `borrow`, `elaboration`, `lowering`, `compile`, `load`, `build`,
  `internal`. There are no finer codes in the compiler today.
- A `load` error, for a file that can't be read or that leads out of the folder, has `file` but no line.
- A `build` error is about something that the module can't have, such as a system call in a library module. It is at the
  call in the request's own crates that leads there, or at the function, if no call in it names the next one, as through a
  trait. Other `build` errors have `"file":null`.
- `macros`: where the macro calls are that led to the place, each with the same fields.
- After a failed build the last good module stays at `output`. (`--incremental` removes it.)
- The compiler has no warnings today, so `warnings` is always empty.

**Not all errors come at once.** A crate that uses a failed one isn't checked, and an error in the syntax hides those in
types. The list has all that the compiler found, up to its limit; `error_count` has the full number.

## Cancel

```json
{"id":9,"do":"cancel","build":7}
```

The `cancel` itself gets `{"id":9,"result":"ok"}`, also if there is nothing to stop.

A new `build` also cancels the one that runs, unless it has `"after":true`. Each request gets exactly one answer, and a
cancelled one gives `{"id":7,"result":"cancelled"}`. It leaves the output as it was. What it had finished is kept, so the
next build is sooner.

The process looks for a cancellation between steps: after reading, between crates, between groups of functions, before
writing. A step isn't cut short.

**`o3` isn't incremental:** the optimizer runs over the whole program each time. So the host asks for `dev` first, and then
sends the same build with a new `id`, `"level":"o3"` and `"after":true`. It runs on a thread of its own, so a later `dev`
request cancels it and doesn't wait for it.

## What it reads, and what it keeps

- **Only `sources`, for a request's crates.** A root, a `mod`, a `#[path]` or an `include_str!` that leaves the folder is
  refused with an error that names the file: by `..`, by an absolute path, or by a link that leads out. The code may come from
  others. The library and the crates from the start may be anywhere, since the command line names them.
- **The library can be files that are made already:** `core=DIR/core.rti` and so on in place of the sources, each with its
  `.rtc` and `.rtb` beside it. Then nothing is compiled into the cache. They have to be from the same compiler, and made by
  `rattle bodies --target wasm32` for `"kind":"program"`, with `--wasm-library` too for `"kind":"library"`. A build refuses
  those of the other kind, so such a process builds one kind.
- **Two processes may share one cache folder,** also at the same time. An entry is written aside and then renamed, and is
  checked before it is used. When the folder is over its limit (5 GB unless `--cache-limit` says otherwise, in bytes), the
  entries that were used longest ago go first, but none that was used in the last day.
- **Memory** isn't measured. After 1,000 dev builds, or as many as `--session-builds` says, the next one starts everything
  over, since what a session keeps only grows.

## Anything else

A line that isn't a request that it knows gets `{"id":null,"result":"refused","text":"..."}`, with the `id` if it could be
read, and the process goes on. If the compiler itself fails in a way that it can't go on from, the process ends without
an answer. The host should start a new one then, and it finds the cache folder as good as before.

## On Windows

- The command line, `sources`, `output` and `--cache` may have `\` or `/`. A `root` in a request always has `/`, as in the
  answers. The library's roots and `--cache` may not start with `\\`, as in `\\server\share`, but `//server/share` is taken.
- `sources` may start with `\\?\`, as the paths do that some programs get from Windows.
- The input is UTF-8 with no byte order mark: a first line that begins with one is refused. .NET Framework and PowerShell 5.1 write
  one when the console's input is UTF-8, unless `[Console]::InputEncoding` is set to `New-Object Text.UTF8Encoding $false` first.
- `sources` may be a link or a junction, or lie below one. A link inside it is followed only to files inside.
- The output can't be replaced while another program has it open without sharing it for deletion. The answer is then a
  `build` error, and the old module stays.

## Panics of the running module

The text is `panicked at app/ship.rt:12:25:` and then the message, with the path as in the errors.

## What to know

- An `o3` build can't be stopped. A cancelled one is answered at once, but its thread runs to the end, and the next `o3`
  waits for it. A second process for `o3` avoids that.
- `ready` comes before the library is compiled. The first build of each `kind` does that, if the cache folder doesn't have
  it, with a note on stderr. It takes 10 to 50 seconds.
- `tests/serve.py COMPILER` drives a process as a host does, and is an example of one.
