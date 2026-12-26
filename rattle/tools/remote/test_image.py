#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""test_image.py IMAGE: runs the container as Cloudflare would, and what may go wrong. It needs Docker and x86-64 Linux.

A small server on this machine stands for the Worker and its bucket. For Bubblewrap the machine has to allow user
namespaces (on Ubuntu 24.04: sysctl kernel.apparmor_restrict_unprivileged_userns=0), as a machine of its own would.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / "service"))
sys.dont_write_bytecode = True

from common import Away, Client, Refused, job_key
from local import free_port
from prove import prove
from small import job

IMAGE = sys.argv.pop(1)
LIMITS = ["--memory", "12g", "--memory-swap", "12g", "--cpus", "4", "--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
# Docker forbids what a virtual machine with its own kernel may allow.
OPEN = ["--security-opt", "seccomp=unconfined", "--security-opt", "apparmor=unconfined", "--security-opt", "systempaths=unconfined"]


def docker(*words, check=True):
    done = subprocess.run(["docker", *map(str, words)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if check and done.returncode:
        raise AssertionError(f"docker {words[0]}: {done.stdout}")
    return done.stdout.strip()


class Kept(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    files = {}

    def serve(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        code, answer = 200, b""
        if self.command == "PUT":
            self.files[self.path] = body
        elif self.command == "DELETE":
            code = 204
            self.files.pop(self.path, None)
        elif self.path in self.files:
            answer = self.files[self.path]
        else:
            code = 404
        self.send_response(code)
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(answer)

    do_GET = do_PUT = do_HEAD = do_DELETE = serve

    def log_message(self, *_):
        pass


class Image(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = ThreadingHTTPServer(("0.0.0.0", 0), Kept)
        threading.Thread(target=cls.store.serve_forever, daemon=True).start()

    def setUp(self):
        Kept.files.clear()
        self.key, self.signing, self.port, self.name = secrets.token_hex(32), secrets.token_hex(32), free_port(), None
        self.client = Client(f"http://127.0.0.1:{self.port}", self.key, 180.0)
        self.addCleanup(self.away)

    def away(self):
        if self.name:
            if sys.exc_info()[0] or self._outcome.result.failures or self._outcome.result.errors:
                print(docker("logs", self.name, check=False)[-6000:], flush=True)
            docker("rm", "-f", self.name, check=False)
            self.name = None

    def up(self, *options, **environment):
        self.name = f"proof-server-{secrets.token_hex(4)}"
        given = {"PROOF_KEY": self.key, "PROOF_SIGNING_KEY": self.signing, "PROOF_STORE": f"http://store.internal:{self.store.server_port}"} | environment
        words = [word for name, value in given.items() for word in ("--env", f"{name}={value}")]
        docker("run", "-d", "--name", self.name, "-p", f"127.0.0.1:{self.port}:8080", "--add-host", "store.internal:host-gateway", *LIMITS, *options, *words, IMAGE)
        return self.client.ask("/state", {})

    def prove(self, numbers):
        pairs = [job(at) for at in numbers]
        specs = [spec for spec, _ in pairs]
        return specs, prove(self.client, specs, {name: data for _, files in pairs for name, data in files.items()})

    def until(self, true):
        end = time.monotonic() + 180
        while not true():
            self.assertLess(time.monotonic(), end, docker("logs", self.name)[-3000:])
            time.sleep(0.1)

    def right_and_wrong(self, sandbox):
        state = self.client.ask("/state", {})
        self.assertEqual((state["about"]["sandbox"], state["closed"], state["confirm"]), (sandbox, None, 1))
        self.assertIn("DEVELOPMENT ONLY", state["about"]["note"])
        specs, ends = self.prove([149, 150, 151])
        self.assertEqual([end["state"] for end in ends], ["passed", "failed", "passed"], ends)
        self.assertIn("goal", ends[1]["bad"])
        print(f"{sandbox}: a proof takes {ends[0]['entries'][0]['record']}", flush=True)
        self.assertEqual(sum(name.startswith("/result/") for name in Kept.files), 2)
        # With a crate below, whose contracts both workers share.
        (low, files), tops = job(149), [job(at) for at in (152, 153, 154, 155)]
        specs = []
        for top, more in tops:
            one = top["crates"][0] | {"deps": [low["crate"]]}
            specs.append(top | {"crates": [*low["crates"], one]})
            files = files | more
        ends = prove(self.client, specs, files)
        self.assertEqual([end["state"] for end in ends], ["passed"] * 4, ends)
        made = docker("exec", self.name, "sh", "-c", "ls -d /work/contracts/*/ | wc -l; du -sm /work/contracts")
        self.assertEqual(made.split()[0], "1")
        print(f"{sandbox}: 4 crates with one below, contracts: {made.split()[1]} MB", flush=True)

    def test_bubblewrap(self):
        self.up(*OPEN, PROOF_SANDBOX="bwrap")
        self.right_and_wrong("bwrap")
        # Nothing here has any right, or may change the program.
        self.assertEqual(docker("exec", self.name, "id", "-u"), "1000")
        self.assertIn("nothing", docker("exec", self.name, "sh", "-c", "touch /service/x /toolchain/x 2>/dev/null || echo nothing"))
        self.assertNotIn(self.key, docker("logs", self.name))
        self.assertNotIn(self.signing, docker("logs", self.name))
        with self.assertRaisesRegex(Refused, "unknown key"):
            Client(f"http://127.0.0.1:{self.port}", "x" * 64).ask("/state", {})

    def test_without_namespaces_it_says_so_and_takes_the_other_sandbox(self):
        self.up()
        self.right_and_wrong("landlock")
        self.assertIn("NO bwrap: ", docker("logs", self.name))

    def test_without_any_sandbox_it_takes_no_job(self):
        flags = 0x10000000  # a new user namespace
        rules = {"defaultAction": "SCMP_ACT_ALLOW", "syscalls": [
            {"names": ["landlock_create_ruleset", "unshare", "clone3"], "action": "SCMP_ACT_ERRNO", "errnoRet": 1},
            {"names": ["clone"], "action": "SCMP_ACT_ERRNO", "errnoRet": 1, "args": [{"index": 0, "value": flags, "valueTwo": flags, "op": "SCMP_CMP_MASKED_EQ"}]},
        ]}  # fmt: skip
        with tempfile.NamedTemporaryFile("w", suffix=".json") as file:
            json.dump(rules, file)
            file.flush()
            state = self.up("--security-opt", f"seccomp={file.name}", "--security-opt", "apparmor=unconfined")
        self.assertEqual((state["about"]["sandbox"], state["workers"]), ("NONE", {}))
        for kind in ("bwrap: ", "landlock: "):
            self.assertIn(kind, state["closed"])
        with self.assertRaisesRegex(Refused, "takes no jobs"):
            self.prove([1])
        time.sleep(3)
        self.assertEqual(self.client.ask("/state", {})["jobs"], {})

    def test_replaced_in_the_middle_of_work(self):
        self.up(*OPEN)
        found = []
        run = threading.Thread(target=lambda: found.append(self.prove(range(200, 224))), daemon=True)
        run.start()
        self.until(lambda: self.client.ask("/state", {})["jobs"].get("passed", 0) >= 4)
        # The new one has an empty disk, as after each sleep. Only the store is the same.
        docker("rm", "-f", self.name)
        time.sleep(2)
        self.up(*OPEN)
        run.join(300)
        self.assertFalse(run.is_alive())
        specs, ends = found[0]
        self.assertEqual({end["state"] for end in ends}, {"passed"})
        # What the first one proved counts still.
        docker("rm", "-f", self.name)
        self.up(*OPEN)
        began = time.monotonic()
        self.assertTrue(all(end["stored"] for end in self.prove(range(200, 224))[1]))
        print(f"24 stored results after a restart in {time.monotonic() - began:.2f} s", flush=True)
        # With another signing key they don't.
        docker("rm", "-f", self.name)
        self.signing = secrets.token_hex(32)
        toolchain = docker("run", "--rm", "--entrypoint", "cat", IMAGE, "/toolchain/DIGEST")
        self.assertIn(f"/result/{job_key(toolchain, specs[0])}", Kept.files)
        self.up(*OPEN)
        self.assertIsNone(self.prove([200])[1][0].get("stored"))

    def test_told_to_stop(self):
        self.up(*OPEN)
        threading.Thread(target=self.quietly, daemon=True).start()
        self.until(lambda: self.client.ask("/state", {})["running"])
        began = time.monotonic()
        docker("stop", "-t", "60", self.name)
        print(f"stopped in {time.monotonic() - began:.1f} s", flush=True)
        self.assertEqual(docker("inspect", "-f", "{{.State.ExitCode}} {{.State.OOMKilled}}", self.name), "0 false")
        log = docker("logs", self.name)
        self.assertRegex(log, r"w[01]: small_\d+ waiting")
        self.assertIn("container: stopped", log)

    def quietly(self):
        try:
            self.prove(range(300, 340))
        except (Away, Refused):
            pass

    def test_without_keys_it_ends(self):
        done = docker("run", "--rm", IMAGE, check=False)
        self.assertIn("PROOF_KEY and PROOF_SIGNING_KEY have to be set", done)

    def test_what_the_image_has(self):
        it = json.loads(docker("inspect", IMAGE))[0]
        self.assertEqual((it["Os"], it["Architecture"], it["Config"]["User"]), ("linux", "amd64", "proofs"))
        self.assertFalse([line for line in it["Config"]["Env"] if "KEY" in line])
        self.assertNotIn("KEY=", docker("history", "--no-trunc", IMAGE))
        inside = docker("run", "--rm", "--entrypoint", "sh", IMAGE, "-c", "ls /service /work; du -sm /toolchain; du -xsm / 2>/dev/null | tail -1")
        self.assertNotIn("keys.json", inside)
        print(inside, flush=True)


if __name__ == "__main__":
    unittest.main(verbosity=2, warnings="ignore")
