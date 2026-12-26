<!-- Copyright 2026 d-rattle contributors -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Proving on several machines

A service that proves crates on as many machines as you give it. One command sends crates and gets the results. Workers may join, leave or die while it runs.

```
prove.py ──► any balancer ──► front ┐        ┌ store: a folder, or a bucket such as Cloudflare R2
                              front ┼───────►│
worker ────► (the same) ────► front ┘        └ board: the queue, one process with one SQLite file
```

**State.** It works on one machine, with tests, and as [one container](Dockerfile), which CI builds and tests. That container has also run on Cloudflare. It hasn't run across several machines yet. The parts are Python with nothing but its standard library.

| To run it | |
|---|---|
| In one container on Cloudflare | [CLOUDFLARE.md](CLOUDFLARE.md). **For development only:** one machine checks each proof, once |
| On your own machines | [GOING-LIVE.md](GOING-LIVE.md). Two machines have to agree on each proof |
| For a trial, here | Below |

## Try it

`toolchain.json` names a built compiler and what it reads. [`release_toolchain.py`](service/release_toolchain.py) makes it from one of the releases in [`toolchains.json`](service/toolchains.json), and [`toolchain.py`](service/toolchain.py) has its fields.

```sh
cd rattle/tools/remote/service
./local.py /tmp/proofs toolchain.json --fronts 2 --workers 4     # prints the address and a key
export PROOF_SERVICE=http://127.0.0.1:PORT PROOF_KEY=…
./prove.py --root ~/my/checkout //some/crate //another/crate     # with all crates below them
./prove.py --root ~/my/checkout --tests //some/crate             # together with its tests
```

**The compiler has to be the one that the checkout pins.** A service has one, and compilers differ in what they can prove. `prove.py` finds the pin in the checkout's top folder or `tools/`: the address of a release (`…/releases/download/toolchain-COMMIT`), a line `compiler_sha=SHA256`, or both. Otherwise name it with `--compiler`. If the service has another one, it says so and proves nothing. Results of one compiler never count for another.

It ends with 0 only if each crate, and each one below it, is proved. `prove.py --status` says who works on what. `test_service.py` runs the tests, and `measure.py` the measurement below.

## What a result means

A job is one crate, with its sources and those of all crates below it. Its key is the SHA-256 of all that, its options and the toolchain. A worker builds the contracts of the crates below, then runs `theorem` and `typing` for the crate.

**`passed` means that two different known workers, with the pinned toolchain, did this for exactly these sources.** The setting `confirm` has the number. `local.py` takes 1, as all its workers are one machine.

- A worker hashes its toolchain when it starts: compiler, checked logic and the library's contracts. It refuses to run if that isn't the digest in the settings.
- It signs each proof with its own secret. The front checks key, toolchain and signature each time it says `passed`. So a forged, damaged or misplaced entry in the store or the queue only costs a new proof.
- **One bad worker can't make a false proof pass.** Its word alone never reaches the store, and it doesn't get the same job twice. If the next worker refuses the crate, it failed, and the answer names both.
- The compiler runs in a sandbox, without network and keys. A worker tries that before its first job, and doesn't start if it fails.
- A worker uses nobody else's results. It keeps contracts that it made itself.
- Remove a worker's secret from the fronts, and none of its results count any more.

**You still trust** each front (it checks the signatures, and has the secrets to do so), that no two workers lie together, and the compiler. Signatures with a public key would take the secrets away from the fronts; Python's library has none.

It checks what `bazel/proofs.bzl` checks for a crate, in fewer steps: the theorem step gets the specs directly. There is no `verdict` yet, so programs aren't linked, and `BUILD` rules with other fields than `deps`, `test_deps`, `const_eval`, `o3` and `visibility` are refused.

## When something goes wrong

| What | Then |
|---|---|
| A worker is told to stop | It gives its job back at once |
| A worker dies or hangs | After `lease` seconds (15) another gets the job. Its own late answer changes nothing |
| The compiler crashes | Up to 3 tries, then `error` |
| A job has no end | It is stopped after `limit` seconds (600), with all its processes: `late` |
| A job needs more memory than `memory_mb` | It is stopped: `large`. The answer says so, and the worker goes on |
| A front or the queue restarts | Everybody asks again. The queue's file has all jobs |
| The queue's file is lost | Whoever waits sends the jobs again. Finished proofs are in the store |
| Two people ask for the same proof | It runs once |
| A source is damaged in the store | It is dropped, and the sender sends it again |
| There is no worker | `prove.py` waits, and says so |

## Several fronts behind one address

**A front keeps nothing.** Each request has all that it needs, and may be sent twice. So any front may answer any request, and a balancer needs no sticky sessions. What isn't stateless: the store, the queue, and each worker's running job.

`balance.py` is enough for a trial. For real use, take any balancer that does TLS, such as Caddy:

```
proofs.example.com {
	reverse_proxy 10.0.0.1:8470 10.0.0.2:8470 {
		health_uri /health
		lb_try_duration 10s
	}
}
```

It has to allow answers after 30 seconds, as workers and people wait in long requests, and bodies of 16 MB. Fronts and the queue speak plain HTTP, so keep them on a private network. **Keys must not cross an open network without TLS.**

**The queue is one process, on purpose.** It does little work, but while it is down no new job starts. With more need than one can give, move it to PostgreSQL (`for update skip locked`); only `board.py` would change.

## Settings

One JSON file for all parts, and one with the secrets (`keys`), readable by the service alone. `local.py` writes both; copy them from there.

| Field | What |
|---|---|
| `toolchain`, `toolchain_files` | The pinned digest, and where a worker has the files |
| `compiler` | Its `commit` and the `sha256` of the program, for the front. `prove.py` compares them with the checkout |
| `store` | `file:/some/folder`, `http://HOST` for a plain server on a private network, or `s3://BUCKET/PREFIX?endpoint=https://ACCOUNT.r2.cloudflarestorage.com` |
| `board`, `board_listen`, `board_file` | Where fronts find the queue, where it listens, and its file |
| `listen`, `front` | Where a front listens, and the address that workers use |
| `confirm` | How many different workers have to prove a crate: 2 if it isn't there |
| `sandbox` | `bwrap`, `bwrap-root`, `namespaces`, `landlock`, `sandbox-exec` or `none`; [`sandbox.py`](service/sandbox.py) says what each needs. If it isn't there, `bwrap`, or `sandbox-exec` on a Mac |
| `threads`, `memory_mb`, `keep_gb` | Processors and memory for a worker's compiler, and room for the contracts that it keeps |
| `contracts` | A folder for them that all workers of one machine share. Without it each has its own |
| `lease`, `limit`, `patience` | Seconds |

For a bucket, each front needs `PROOF_STORE_KEY_ID` and `PROOF_STORE_SECRET` in its environment. Workers and people never see them. Give a worker only its own secret, not the whole file.

**Who gets a key.** A person's key lets them have crates proved. It can't make anything count as proved. Still, don't give one to code from strangers: it can fill the store and keep the workers busy. Run workers as a user that can read nothing else.

## Measured

All on one shared x86-64 Linux machine with 48 threads, of which these runs could use 24, on 26 December 2026.

**This service**, with 1,000 different small crates (`measure.py`), the compiler of 7538f03e2 and one thread for each worker. Ten of the crates promise too much. Each run started with an empty store. `confirm` was 1, and there was no sandbox yet. With 2, each proof costs twice as much.

| Workers | Time | Proofs a second | Load at start and end | Wrong answers | The 990 good ones once more |
|---|---|---|---|---|---|
| 1 | 1,791 s | 0.56 | 6, 5 | 0 | 0.15 s |
| 2 | 957 s | 1.04 | 13, 6 | 0 | 0.20 s |
| 4 | 457 s | 2.19 | 8, 14 | 0 | 0.13 s |
| 8 | 237 s | 4.22 | 5, 19 | 0 | 0.14 s |
| 16 | 150 s | 6.65 | 16, 23 | 0 | 0.15 s |

A proof takes 1.8 s (median), and 2.4 s with 16 workers, which share 12 cores. So on one machine it scales evenly up to 8.

**What more machines can bring** was measured before, with a ready-made server for Bazel, NativeLink 1.10.3, and all proofs of the compiler (1,681 steps). One worker with 12 threads took 42.2 minutes, and two took 27.7: **1.5 times as fast**. The host was busier during the second. The last 10 minutes went mostly into copying inputs, and 47 GB of outputs were stored. This service doesn't store contracts, so each worker makes them itself, once.

## Next

1. Workers on two or more machines, with the same `measure.py`.
2. A prover that stays loaded. Nearly all of a small proof's time is loading the library's contracts, so this can bring more than more machines.
3. `verdict`, for programs.
