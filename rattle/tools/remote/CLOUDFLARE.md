<!-- Copyright 2026 d-rattle contributors -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# The proof service in one Cloudflare container

One container with 4 processors: the queue, one front and two workers. A Worker starts it with the first request, lets in only those with the key, and keeps sources and results in an R2 bucket. It sleeps after 15 minutes without a request.

> **For development only.** Two workers in one container are one machine. So one proof is enough here (`confirm` is 1), and nobody checks this machine's word. **Don't let a merge, or a cache that a merge trusts, take these results.** `prove.py` says so each time.

## Before you start

- **No proof has run on Cloudflare yet.** The container starts there and answers. CI tests the image in Docker, also with the rights that processes have on Cloudflare, and the Worker with stand-ins.
- **Which sandbox works there isn't documented.** There every process has what root may do, whatever its user is, and the kernel has no Landlock. The container tries four sandboxes, and in each one tries to read the keys, reach a network, see other processes and more. `prove.py --status` names the one that it uses, why it refused the others, and what the machine allows. If none is good, the service takes no jobs.
- You need Docker, Node and a Cloudflare plan that has containers.

## 1. The image

`main` publishes each tested image as `ghcr.io/disturbing/rattle-proof-server:COMMIT`. A pull request's image is the artifact `proof-server-image` of its `proof-server` run:

```sh
gh run download RUN -R disturbing/rattle -n proof-server-image
gunzip -c rattle-proof-server.tar.gz | docker load
```

Cloudflare can't read ghcr.io, so copy it. The last line prints the name for step 3, which ends with `@sha256:` and the image's digest:

```sh
docker tag rattle-proof-server rattle-proof-server:COMMIT
npx wrangler containers push rattle-proof-server:COMMIT
docker image inspect --format '{{join .RepoDigests "\n"}}' rattle-proof-server:COMMIT | grep registry.cloudflare.com
```

Without Docker, [`crane`](https://github.com/google/go-containerregistry/tree/main/cmd/crane) can upload the artifact itself. The credentials end after 15 minutes. `crane digest` prints the digest for step 3:

```sh
gunzip -k rattle-proof-server.tar.gz
npx wrangler containers registries credentials registry.cloudflare.com --push --pull --json > login.json
jq -j .password login.json | crane auth login registry.cloudflare.com -u "$(jq -r .username login.json)" --password-stdin
rm login.json
crane push rattle-proof-server.tar registry.cloudflare.com/ACCOUNT/rattle-proof-server:COMMIT
crane digest registry.cloudflare.com/ACCOUNT/rattle-proof-server:COMMIT
crane auth logout registry.cloudflare.com
```

## 2. The bucket

```sh
npx wrangler r2 bucket create rattle-proofs-development
npx wrangler r2 bucket lifecycle add rattle-proofs-development old "" --expire-days 90
```

It is for this service only. Use no bucket that holds results which a merge trusts.

## 3. The Worker

In `cloudflare/`, put the image's name in place of `IMAGE` in a copy of `wrangler.jsonc`. It has your account's number, so don't commit it.

```sh
sed 's|"IMAGE"|"registry.cloudflare.com/ACCOUNT/rattle-proof-server@sha256:DIGEST"|' wrangler.jsonc > wrangler.mine.jsonc
npx wrangler deploy -c wrangler.mine.jsonc
```

Until step 4 it refuses everybody.

## 4. The two keys

```sh
umask 077; openssl rand -hex 32 > ~/.proof-key
npx wrangler secret put PROOF_KEY -c wrangler.mine.jsonc < ~/.proof-key
openssl rand -hex 32 | npx wrangler secret put PROOF_SIGNING_KEY -c wrangler.mine.jsonc
```

- `PROOF_KEY` lets people in. Whoever has it can have crates proved and read their results.
- `PROOF_SIGNING_KEY` signs the results. Nobody needs a copy. With a new one, no older result counts.

The next request replaces a container that runs with older keys.

## 5. Try it

```sh
export PROOF_SERVICE=https://rattle-proof-server.SUBDOMAIN.workers.dev PROOF_KEY="$(cat ~/.proof-key)"
curl "$PROOF_SERVICE/health"                          # {"ok":true}, and starts nothing
./service/prove.py --status                           # starts it: see the sandbox, and two workers after a while
./service/prove.py --root ~/my/checkout //some/crate
```

Send a crate with a false promise too, and see it fail.

## Limits

| What | How much |
|---|---|
| One job's memory | 5 GB. With more it ends with `large`, and the container goes on. Prove such a crate on a larger machine |
| One job's time | 15 minutes |
| Contracts of the crates below | 10 GB, which both workers share. That is some 20 crates. The disk is empty after each start, and then they are made again |
| At once | 2 jobs, with 2 threads each |

When the container stops, whoever waits sends the jobs again by itself. What was proved is in the bucket.

## Changes

| What | How |
|---|---|
| Another version | Steps 1 and 3 with its commit. The next request replaces the container that runs |
| Back to the one before | Step 3 with the old commit, or `npx wrangler rollback -c wrangler.mine.jsonc` |
| Another compiler | Change the release in [`Dockerfile`](Dockerfile). Older results don't count for it |
| Shut everybody out | `npx wrangler secret delete PROOF_KEY -c wrangler.mine.jsonc` |
| Remove it | `npx wrangler delete -c wrangler.mine.jsonc`, then the image and the bucket |
| Prove locally again | Nothing depends on the service. Use Bazel as before |
