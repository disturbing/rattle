;; The host that a compiled Rattle program needs, for runtimes that give WASI: Wasmtime and Wasmer.
;; It is portable/host.mjs again: the backend's six imports and the memory, with the system calls of
;; `rattle interpret`, a clock that only sleeping moves, and clock_getres's 1 ns. Run a program with
;;   wasmtime run --preload host=host.wasm --invoke fN program.wasm
;; where fN is the program's last function, its entry. The ending goes to standard error last, as
;; portable/run.mjs writes it. Its own scratch space is the first 64 bytes, which programs leave alone.
(module
  (import "wasi_snapshot_preview1" "fd_write" (func $fd_write (param i32 i32 i32 i32) (result i32)))
  (import "wasi_snapshot_preview1" "fd_read" (func $fd_read (param i32 i32 i32 i32) (result i32)))
  (import "wasi_snapshot_preview1" "proc_exit" (func $proc_exit (param i32)))
  ;; 16 MiB: enough for a program's stack and data. It grows for the heap.
  (memory (export "m") (export "memory") 256 65536)
  (global $time (mut i64) (i64.const 0))
  (data (i32.const 32) "overflowed\0apanicked\0aexited ")

  ;; Writes bytes from memory to a file, and gives the count or a negated error.
  (func $write (param $fd i64) (param $at i64) (param $size i64) (result i64)
    (local $error i32)
    (i32.store (i32.const 0) (i32.wrap_i64 (local.get $at)))
    (i32.store (i32.const 4) (i32.wrap_i64 (local.get $size)))
    (local.set $error (call $fd_write (i32.wrap_i64 (local.get $fd)) (i32.const 0) (i32.const 1) (i32.const 8)))
    (if (result i64) (local.get $error)
      (then (i64.sub (i64.const 0) (i64.extend_i32_u (local.get $error))))
      (else (i64.extend_i32_u (i32.load (i32.const 8))))))

  (func $read (param $fd i64) (param $at i64) (param $size i64) (result i64)
    (local $error i32)
    (i32.store (i32.const 0) (i32.wrap_i64 (local.get $at)))
    (i32.store (i32.const 4) (i32.wrap_i64 (local.get $size)))
    (local.set $error (call $fd_read (i32.wrap_i64 (local.get $fd)) (i32.const 0) (i32.const 1) (i32.const 8)))
    (if (result i64) (local.get $error)
      (then (i64.sub (i64.const 0) (i64.extend_i32_u (local.get $error))))
      (else (i64.extend_i32_u (i32.load (i32.const 8))))))

  ;; "exited N", then a newline, to standard error, and the exit itself.
  (func $exit (param $status i64)
    (local $at i32) (local $n i32)
    (local.set $n (i32.and (i32.wrap_i64 (local.get $status)) (i32.const 255)))
    (drop (call $write (i64.const 2) (i64.const 52) (i64.const 7)))
    ;; The digits, from the end of the scratch space backward.
    (i32.store8 (i32.const 31) (i32.const 10))
    (local.set $at (i32.const 31))
    (loop $digit
      (local.set $at (i32.sub (local.get $at) (i32.const 1)))
      (i32.store8 (local.get $at) (i32.add (i32.const 48) (i32.rem_u (local.get $n) (i32.const 10))))
      (local.set $n (i32.div_u (local.get $n) (i32.const 10)))
      (br_if $digit (local.get $n)))
    (drop (call $write (i64.const 2) (i64.extend_i32_u (local.get $at))
      (i64.extend_i32_u (i32.sub (i32.const 32) (local.get $at)))))
    (call $proc_exit (i32.and (i32.wrap_i64 (local.get $status)) (i32.const 255)))
    (unreachable))

  (func (export "0")
    (drop (call $write (i64.const 2) (i64.const 32) (i64.const 11)))
    (call $proc_exit (i32.const 70))
    (unreachable))

  (func (export "1")
    (drop (call $write (i64.const 2) (i64.const 43) (i64.const 9)))
    (call $proc_exit (i32.const 134))
    (unreachable))

  ;; A system call, by its number in Linux on x86-64; `report`'s is 2^32.
  (func (export "2") (param $number i64) (param $a i64) (param $b i64) (param $c i64)
      (param $d i64) (param $e i64) (param $f i64) (result i64)
    (if (i64.eq (local.get $number) (i64.const 0))  ;; read
      (then (return (call $read (local.get $a) (local.get $b) (local.get $c)))))
    (if (i64.eq (local.get $number) (i64.const 1))  ;; write
      (then
        (if (i64.gt_u (i64.sub (local.get $a) (i64.const 1)) (i64.const 1))
          (then (return (i64.const -9))))
        (return (call $write (local.get $a) (local.get $b) (local.get $c)))))
    (if (i64.eq (local.get $number) (i64.const 4294967296))  ;; report
      (then (return (call $write (i64.const 2) (local.get $a) (local.get $b)))))
    (if (i64.eq (local.get $number) (i64.const 231))  ;; exit_group
      (then (call $exit (local.get $a))))
    (if (i64.eq (local.get $number) (i64.const 228))  ;; clock_gettime
      (then
        (i64.store (i32.wrap_i64 (local.get $b)) (i64.div_u (global.get $time) (i64.const 1000000000)))
        (i64.store (i32.add (i32.wrap_i64 (local.get $b)) (i32.const 8))
          (i64.rem_u (global.get $time) (i64.const 1000000000)))
        (return (i64.const 0))))
    (if (i64.eq (local.get $number) (i64.const 229))  ;; clock_getres: 1 ns, as Linux gives
      (then
        (if (i64.ne (local.get $b) (i64.const 0))
          (then
            (i64.store (i32.wrap_i64 (local.get $b)) (i64.const 0))
            (i64.store (i32.add (i32.wrap_i64 (local.get $b)) (i32.const 8)) (i64.const 1))))
        (return (i64.const 0))))
    (if (i64.eq (local.get $number) (i64.const 35))  ;; nanosleep
      (then
        (global.set $time (i64.add (global.get $time)
          (i64.add (i64.mul (i64.load (i32.wrap_i64 (local.get $a))) (i64.const 1000000000))
            (i64.load (i32.add (i32.wrap_i64 (local.get $a)) (i32.const 8))))))
        (return (i64.const 0))))
    (drop (call $write (i64.const 2) (i64.const 32) (i64.const 0)))
    (call $proc_exit (i32.const 71))
    (unreachable))

  ;; New zeroed pages, or 0.
  (func $grow (param $size i64) (result i64)
    (local $old i32)
    (local.set $old (memory.grow (i32.wrap_i64 (i64.div_u (i64.add (local.get $size) (i64.const 65535)) (i64.const 65536)))))
    (if (result i64) (i32.eq (local.get $old) (i32.const -1))
      (then (i64.const 0))
      (else (i64.mul (i64.extend_i32_u (local.get $old)) (i64.const 65536)))))

  (func (export "3") (param $size i64) (result i64)
    (call $grow (local.get $size)))

  (func (export "4") (param $at i64) (param $size i64) (result i64)
    (i64.const 0))

  (func (export "5") (param $at i64) (param $size i64) (param $new i64) (result i64)
    (local $moved i64) (local $kept i64)
    (local.set $moved (call $grow (local.get $new)))
    (if (i64.eqz (local.get $moved)) (then (return (i64.const 0))))
    (local.set $kept (select (local.get $size) (local.get $new) (i64.lt_u (local.get $size) (local.get $new))))
    (memory.copy (i32.wrap_i64 (local.get $moved)) (i32.wrap_i64 (local.get $at)) (i32.wrap_i64 (local.get $kept)))
    (local.get $moved))
)
