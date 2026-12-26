<!-- Copyright 2026 d-rattle contributors -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Going live on your own machines: one front and N workers

[CLOUDFLARE.md](CLOUDFLARE.md) has the smaller way, one container.

**Nothing here opens a port to the internet.** The front listens on its own machine only. Workers and people reach it through SSH, which these machines have already. Two different workers have to prove each crate before it counts.

**Not tried yet:** these exact steps on real machines, and several machines. A worker tests its sandbox when it starts, and doesn't start if it fails.

## 1. Machines

| | Front and queue | Each worker machine |
|---|---|---|
| System | Linux with systemd | The same, x86-64 with AVX2 |
| Python | 3.11 or newer | 3.11 or newer |
| Processor, memory | 1 core, 1 GB | 2 threads and 5 GB for each worker; large crates need up to 13 GB |
| Disk | 10 GB | 5 GB, and 20 GB for each worker (`keep_gb`) |
| Open ports | SSH, for the workers and people only | None |

**Use at least two worker machines.** Two workers on one machine agree even if that machine is bad.

Choose `FRONT` (the front's address) and names for the workers, such as `w1` and `w2`. Names have letters, digits and `_`.

## 2. Keys, made by the owner

On your own computer, in this folder. It prints no secret.

```sh
./service/keys.py ~/proof-keys --people me --workers w1 w2
for w in w1 w2; do ssh-keygen -t ed25519 -N '' -C "proofs $w" -f ~/proof-keys/workers/$w/tunnel; done
```

| File | Goes to |
|---|---|
| `front/keys.json` | The front only |
| `workers/w1/` | Worker `w1` only |
| `people/me.key` | You |

**How a worker proves who it is:** its SSH key opens a tunnel to the front and nothing else. Its own secret logs it in and signs each proof. The front has the list of known workers.

## 3. The toolchain, once

It comes from the release that your checkouts pin. [`toolchains.json`](service/toolchains.json) has the known ones, with the SHA-256 of each file.

```sh
./service/release_toolchain.py 22a629a34 ~/proof-toolchain      # downloads and checks it; 1.2 GB
```

It prints two fields for the settings below: `toolchain`, here `DIGEST`, and `compiler`, here `COMPILER`.

## 4. The front

```sh
ssh FRONT 'sudo useradd --system --create-home --home-dir /srv/proofs --shell /usr/sbin/nologin proofs; sudo install -d -o proofs -m 700 /srv/proofs/service /srv/proofs/store'
tar cz service | ssh FRONT 'sudo -u proofs tar xz -C /srv/proofs'
ssh FRONT 'sudo -u proofs sh -c "umask 077; cat > /srv/proofs/keys.json"' < ~/proof-keys/front/keys.json
ssh FRONT 'sudo -u proofs tee /srv/proofs/settings.json' <<'END'
{"toolchain": "DIGEST", "compiler": COMPILER, "confirm": 2, "keys": "keys.json", "store": "file:/srv/proofs/store",
 "board": "http://127.0.0.1:8471", "board_listen": "127.0.0.1:8471", "board_file": "/srv/proofs/board.sqlite",
 "listen": "127.0.0.1:8470"}
END
ssh FRONT 'sudo tee /etc/systemd/system/proofs@.service' <<'END'
[Unit]
Description=Proofs: %i
After=network.target
[Service]
User=proofs
ExecStart=/usr/bin/python3 -B /srv/proofs/service/%i.py /srv/proofs/settings.json
Restart=always
RestartSec=2
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ReadWritePaths=/srv/proofs
[Install]
WantedBy=multi-user.target
END
ssh FRONT 'sudo systemctl daemon-reload && sudo systemctl enable --now proofs@board proofs@front && sleep 2 && curl -s http://127.0.0.1:8470/health'
```

It answers `{"ok":true}`. Then let each worker's SSH key open the tunnel, and nothing more:

```sh
for w in w1 w2; do echo "restrict,port-forwarding,permitopen=\"127.0.0.1:8470\" $(cat ~/proof-keys/workers/$w/tunnel.pub)"; done |
  ssh FRONT 'sudo install -d -o proofs -m 700 /srv/proofs/.ssh; sudo -u proofs tee -a /srv/proofs/.ssh/authorized_keys'
```

## 5. Each worker

For the machine `HOST` and its worker `W`:

```sh
ssh HOST 'sudo apt-get install -y bubblewrap python3; sudo useradd --system --create-home --home-dir /srv/proofs --shell /usr/sbin/nologin proofs; sudo install -d -o proofs -m 700 /srv/proofs/service /srv/proofs/.ssh'
tar cz service | ssh HOST 'sudo -u proofs tar xz -C /srv/proofs'
tar cz -C ~/proof-toolchain . | ssh HOST 'sudo install -d -o proofs /srv/proofs/toolchain && sudo -u proofs tar xz -C /srv/proofs/toolchain'
ssh HOST 'sudo -u proofs sh -c "umask 077; cat > /srv/proofs/keys.json"' < ~/proof-keys/workers/W/keys.json
ssh HOST 'sudo -u proofs sh -c "umask 077; cat > /srv/proofs/.ssh/tunnel"' < ~/proof-keys/workers/W/tunnel
ssh-keyscan -t ed25519 FRONT > front.host        # compare it with /etc/ssh/ssh_host_ed25519_key.pub on the front
ssh HOST 'sudo -u proofs tee /srv/proofs/.ssh/known_hosts' < front.host
ssh HOST 'sudo -u proofs tee /srv/proofs/settings.json' <<'END'
{"toolchain": "DIGEST", "toolchain_files": "toolchain/toolchain.json", "keys": "keys.json",
 "front": "http://127.0.0.1:8470", "threads": 2, "memory_mb": 13000, "keep_gb": 20}
END
ssh HOST 'sudo tee /etc/systemd/system/proof-tunnel.service' <<'END'
[Unit]
After=network-online.target
[Service]
User=proofs
ExecStart=/usr/bin/ssh -N -i /srv/proofs/.ssh/tunnel -o ExitOnForwardFailure=yes -o ServerAliveInterval=10 -o ServerAliveCountMax=3 -L 127.0.0.1:8470:127.0.0.1:8470 proofs@FRONT
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
END
ssh HOST 'sudo tee /etc/systemd/system/proof-worker@.service' <<'END'
[Unit]
After=proof-tunnel.service
[Service]
User=proofs
ExecStart=/usr/bin/python3 -B /srv/proofs/service/worker.py /srv/proofs/settings.json %i /srv/proofs/work-%i
Restart=always
RestartSec=5
Nice=10
MemoryMax=14G
TimeoutStopSec=60
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ReadWritePaths=/srv/proofs
[Install]
WantedBy=multi-user.target
END
ssh HOST 'sudo systemctl daemon-reload && sudo systemctl enable --now proof-tunnel proof-worker@W && sleep 20 && sudo journalctl -u proof-worker@W -n 5 --no-pager'
```

It says `W: ready`. If it says that **the sandbox doesn't work here**, the system forbids `bwrap` its user namespaces, as Ubuntu 24.04 does by default. Give `bwrap` its AppArmor profile (package `apparmor-profiles`, `bwrap-userns-restrict`), or set `"sandbox": "landlock"`, which needs none. Don't set `"sandbox": "none"`.

## 6. Use it

```sh
ssh -N -L 8470:127.0.0.1:8470 FRONT &
export PROOF_SERVICE=http://127.0.0.1:8470 PROOF_KEY="$(cat ~/proof-keys/people/me.key)"
./service/prove.py --status
./service/prove.py --root ~/my/checkout //some/crate
```

**Before you rely on it**, send a crate with a promise that is false, and see it fail. Then stop one worker in the middle of a job, and see another finish it.

Don't give a person's key to CI jobs that run code from pull requests.

## 7. Changes

| What | How |
|---|---|
| Another worker | Steps 2 and 5 with its name, then copy `front/keys.json` again and `systemctl restart proofs@front` |
| A worker leaves for a while | `systemctl stop proof-worker@W`. Its job goes to another |
| A worker isn't trusted any more | Delete its line from the front's `keys.json` and from `authorized_keys`, and restart `proofs@front`. Its results stop counting at once, old ones too |
| New service code | Copy `service` again and restart: queue, front, workers. Nothing is lost |
| New compiler | Step 3 again. Copy the toolchain and put the new `DIGEST` into all `settings.json` and `COMPILER` into the front's, then restart. Workers with the old one are refused, and old results don't count. To go back, put the old digest and files back: the old results count again |

## 8. Back to local proofs

Nothing depends on the service: Bazel and CI don't know it. So close the tunnel and prove as before, with `bazel build` or `bazel test`. To stop everything: `sudo systemctl disable --now proofs@front proofs@board` on the front, and `sudo systemctl disable --now 'proof-worker@W' proof-tunnel` on each worker.
