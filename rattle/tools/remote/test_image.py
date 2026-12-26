#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""test_image.py IMAGE: runs the container as Cloudflare would, and what may go wrong. It needs Docker and x86-64 Linux.

A small server on this machine stands for the Worker and its bucket. For Bubblewrap the machine has to allow user
namespaces (on Ubuntu 24.04: sysctl kernel.apparmor_restrict_unprivileged_userns=0), as a machine of its own would.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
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
from sandbox import TRIES
from small import job

IMAGE = sys.argv.pop(1)
LIMITS = ["--memory", "12g", "--memory-swap", "12g", "--cpus", "4", "--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
# Docker forbids what a virtual machine with its own kernel may allow.
OPEN = ["--security-opt", "seccomp=unconfined", "--security-opt", "apparmor=unconfined", "--security-opt", "systempaths=unconfined"]
# On Cloudflare each process has what root may do, whatever its user is. Docker gives that only to root. So this starts as root,
# becomes the image's user, keeps everything and then runs the command.
LIKE_CLOUDFLARE = """
import ctypes, os, sys
c = ctypes.CDLL(None, use_errno=True)
bits = next(int(line.split()[1], 16) for line in open("/proc/self/status") if line.startswith("CapBnd"))
c.prctl(8, 1, 0, 0, 0)
os.setgroups([]); os.setresgid(1000, 1000, 1000); os.setresuid(1000, 1000, 1000)
half = [bits & 0xFFFFFFFF] * 3 + [bits >> 32] * 3
assert c.capset((ctypes.c_uint32 * 2)(0x20080522, 0), (ctypes.c_uint32 * 6)(*half)) == 0
assert all(c.prctl(47, 2, at, 0, 0) == 0 for at in range(64) if bits >> at & 1)
os.execvp(sys.argv[1], sys.argv[1:])
"""
NEW_USER = 0x10000000  # the flag for a new user namespace


def refusing(*kinds):
    """A seccomp profile that refuses these things and allows all else."""
    no = lambda names, error=1, **more: {"names": names, "action": "SCMP_ACT_ERRNO", "errnoRet": error} | more
    rules = {
        "landlock": [no(["landlock_create_ruleset"], 38)],
        "pivot": [no(["pivot_root"], 22)],
        "user": [no(["clone3"], 38), no(["unshare", "clone"], args=[{"index": 0, "value": NEW_USER, "valueTwo": NEW_USER, "op": "SCMP_CMP_MASKED_EQ"}])],
        "mount": [no(["mount"])],
    }
    return json.dumps({"defaultAction": "SCMP_ACT_ALLOW", "syscalls": [rule for kind in kinds for rule in rules[kind]]})


def docker(*words, check=True):
    try:
        done = subprocess.run(["docker", *map(str, words)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        look = """ps -eo pid,ppid,pgid,stat,wchan:32,user,args | grep -E 'service/|bwrap|runc|shim' | cut -c1-200
            for p in $(pgrep -f /service/); do echo "== $p"; grep -E '^(State|PPid|NSpid|SigBlk|ShdPnd|SigPnd)' /proc/$p/status; sudo -n cat /proc/$p/stack; done
            docker ps -a; sudo -n dmesg | tail -20"""
        print(subprocess.run(look, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True).stdout[-12000:], flush=True)
        raise AssertionError(f"docker {words[0]} doesn't end") from None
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

    def like_cloudflare(self, *refused, command=("python3", "/service/container.py"), **environment):
        """Starts the image as Cloudflare does, on a system that refuses these things."""
        with tempfile.NamedTemporaryFile("w", suffix=".json") as file:
            file.write(refusing("landlock", *refused))
            file.flush()
            options = [*OPEN[2:], "--security-opt", f"seccomp={file.name}", "--cap-add", "ALL", "--user", "0", "--entrypoint", "python3"]
            return self.up(*options, limits=LIMITS[:6], command=["-c", LIKE_CLOUDFLARE, *command], **environment)

    def up(self, *options, limits=LIMITS, command=(), **environment):
        self.name = f"proof-server-{secrets.token_hex(4)}"
        given = {"PROOF_KEY": self.key, "PROOF_SIGNING_KEY": self.signing, "PROOF_STORE": f"http://store.internal:{self.store.server_port}"} | environment
        words = [word for name, value in given.items() for word in ("--env", f"{name}={value}")]
        docker("run", "-d", "--name", self.name, "-p", f"127.0.0.1:{self.port}:8080", "--add-host", "store.internal:host-gateway", *limits, *options, *words, IMAGE, *command)
        return self.client.ask("/state", {})

    def prove(self, numbers):
        pairs = [job(at) for at in numbers]
        specs = [spec for spec, _ in pairs]
        return specs, self.ends(specs, {name: data for _, files in pairs for name, data in files.items()})

    def ends(self, specs, files):
        """What `prove` gives, or a failure if that takes too long."""
        found, client = [], self.client

        def ask():
            try:
                found.append(prove(client, specs, files))
            except Exception as error:
                found.append(error)

        run = threading.Thread(target=ask, daemon=True)
        run.start()
        run.join(300)
        self.assertTrue(found, "no end after 300 s")
        if isinstance(found[0], Exception):
            raise found[0]
        return found[0]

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
        ends = self.ends(specs, files)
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

    def test_like_cloudflare(self):
        state = self.like_cloudflare()
        self.assertIn("CapPrm: 000001ffffffffff", state["about"]["machine, process"])
        # What made it refuse all jobs there.
        plain = docker("exec", "--user", "0", self.name, "python3", "-c", LIKE_CLOUDFLARE, "bwrap", "--ro-bind", "/", "/", "true", check=False)
        self.assertIn("bwrap: Unexpected capabilities but not setuid, old file caps config?", plain)
        self.right_and_wrong("bwrap")
        # Only a worker that needs them for its sandbox keeps the capabilities.
        self.assertEqual(self.with_capabilities(), {"container.py"})

    def test_like_cloudflare_without_user_namespaces(self):
        self.like_cloudflare("user")
        self.right_and_wrong("bwrap-root")
        self.assertEqual(self.with_capabilities(), {"container.py", "worker.py"})

    def test_like_cloudflare_where_bubblewrap_fails(self):
        self.like_cloudflare("user", "pivot")
        self.right_and_wrong("namespaces")

    def test_like_cloudflare_told_to_stop(self):
        for refused, kind in ((["user"], "bwrap-root"), (["user", "pivot"], "namespaces")):
            state = self.like_cloudflare(*refused)
            self.assertEqual(state["about"]["sandbox"], kind)
            threading.Thread(target=self.quietly, daemon=True).start()
            self.until(lambda: self.client.ask("/state", {})["running"])
            docker("stop", "-t", "60", self.name)
            self.assertEqual(docker("inspect", "-f", "{{.State.ExitCode}}", self.name), "0")
            self.assertRegex(docker("logs", self.name), r"w[01]: small_\d+ waiting")
            docker("rm", "-f", self.name)

    def test_like_cloudflare_without_anything(self):
        state = self.like_cloudflare("user", "mount")
        self.assertEqual((state["about"]["sandbox"], state["workers"]), ("NONE", {}))
        for kind in ("bwrap: ", "bwrap-root: ", "namespaces: ", "landlock: "):
            self.assertIn(kind, state["closed"])
        self.assertIn("Function not implemented", state["closed"])
        for name in ("process", "kernel", "max_user_namespaces", "a plain user may unshare user", "user 0 may unshare"):
            self.assertTrue(state["about"][f"machine, {name}"])
        print(json.dumps(state["about"], indent=1), flush=True)

    def test_the_trial_finds_what_a_sandbox_lets_through(self):
        # Without one, each of the things it tries has to work here, or it would prove nothing.
        self.like_cloudflare("user")
        code = """
import sys; sys.path.insert(0, "/service")
import sandbox
from toolchain import Toolchain
box = sandbox.Sandbox("landlock", Toolchain("/toolchain/toolchain.json"))
box.words = lambda command, writes: command
for what, words in dict(sandbox.TRIES).items():
    sandbox.TRIES = {what: words}
    try:
        box.check("/work/keys.json", "/work/trial", sys.argv[1])
        print("MISSED", what)
    except SystemExit as error:
        print("found" if words in str(error) else error, what)
"""
        found = docker("exec", "--user", "0", self.name, "python3", "-c", LIKE_CLOUDFLARE, "python3", "-B", "-c", code, f"store.internal:{self.store.server_port}")
        self.assertEqual(found.splitlines(), [f"found {what}" for what in TRIES])

    def with_capabilities(self):
        code = """
import glob
for at in glob.glob("/proc/[0-9]*"):
    try:
        if any(line.startswith("CapPrm") and int(line.split()[1], 16) for line in open(at + "/status")):
            print(next((word.rpartition("/")[2] for word in open(at + "/cmdline").read().split(chr(0)) if word.startswith("/service/")), ""))
    except OSError:
        pass
"""
        # The command itself starts as root and shows as an empty line.
        return set(docker("exec", "--user", "0", self.name, "python3", "-c", code).split())

    def test_without_any_sandbox_it_takes_no_job(self):
        flags = NEW_USER
        rules = {"defaultAction": "SCMP_ACT_ALLOW", "syscalls": [
            {"names": ["landlock_create_ruleset", "unshare", "clone3"], "action": "SCMP_ACT_ERRNO", "errnoRet": 1},
            {"names": ["clone"], "action": "SCMP_ACT_ERRNO", "errnoRet": 1, "args": [{"index": 0, "value": flags, "valueTwo": flags, "op": "SCMP_CMP_MASKED_EQ"}]},
        ]}  # fmt: skip
        with tempfile.NamedTemporaryFile("w", suffix=".json") as file:
            json.dump(rules, file)
            file.flush()
            state = self.up("--security-opt", f"seccomp={file.name}", "--security-opt", "apparmor=unconfined")
        self.assertEqual((state["about"]["sandbox"], state["workers"]), ("NONE", {}))
        for kind in ("bwrap: ", "bwrap-root: ", "namespaces: ", "landlock: "):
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

    def test_another_compiler(self):
        """A checkout that pins another compiler gets no proof, and one that pins this gets one."""
        compiler = self.up(*OPEN)["compiler"]
        print(f"compiler: {compiler}", flush=True)
        spec, files = job(149)
        name, one = spec["crate"], spec["crates"][0]
        with tempfile.TemporaryDirectory() as at:
            crate = Path(at) / name
            for path, sum in one["files"].items():
                (crate / path).parent.mkdir(parents=True, exist_ok=True)
                (crate / path).write_bytes(files[sum])
            (crate / "BUILD.bazel").write_text(f'rattle_library(\n    name = "{name}",\n)\n')
            pin = Path(at) / "compiler.sh"
            asked = [sys.executable, "-B", Path(__file__).resolve().parent / "service/prove.py", "--root", at, f"//{name}"]
            environment = os.environ | {"PROOF_KEY": self.key, "PROOF_SERVICE": f"http://127.0.0.1:{self.port}"}
            for text, code, says in (
                ("nothing\n", 1, "doesn't pin a compiler"),
                (f"compiler_sha={'0' * 64}\n", 1, "NOTHING WAS PROVED"),
                ("url=https://example.com/releases/download/toolchain-000000000\n", 1, "NOTHING WAS PROVED"),
                (f"url=https://example.com/releases/download/toolchain-{compiler['commit'][:9]}\ncompiler_sha={compiler['sha256']}\n", 0, "1 of 1 crates proved"),
            ):
                pin.write_text(text)
                done = subprocess.run(asked, env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=180)
                self.assertEqual(done.returncode, code, done.stdout)
                self.assertIn(says, done.stdout)
        with self.assertRaisesRegex(Refused, "proves with the compiler"):
            prove(self.client, [spec], files, compiler="0" * 64)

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
