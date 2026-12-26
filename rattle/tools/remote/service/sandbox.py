# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Runs the compiler where it sees the toolchain and its job's folder, but no key and no network.

- `bwrap`, Bubblewrap, on Linux. It needs user namespaces, which some systems forbid.
- `landlock` on Linux, for those: confine.py, which needs no namespaces.
- `sandbox-exec` on a Mac.

A worker tries it before its first job and doesn't start if it lets too much through. Nothing turns it off but the setting
`"sandbox": "none"`, for a trial.
"""
from pathlib import Path
import shutil
import socket
import subprocess
import sys

KINDS = ("bwrap", "landlock", "sandbox-exec", "none")
SYSTEM = ["/usr", "/bin", "/lib", "/lib64", "/etc/ld.so.cache"]
# What a crate that got the compiler to do its will would try. Each prints `did` if it works.
PROBE = """
import os, socket, sys
what, secret, folder, port, parent = sys.argv[1:]
if what == "work":
    open(folder + "/tried", "w").write("yes")
    assert open(folder + "/tried").read() == "yes"
elif what == "read":
    open(secret).read()
elif what == "write":
    open(secret + ".tried", "w").write("no")
elif what == "connect":
    socket.create_connection(("127.0.0.1", int(port)), 5)
elif what == "signal":
    os.kill(int(parent), 0)
elif what == "environment":
    open(f"/proc/{parent}/environ", "rb").read()
print("did")
"""
TRIES = {
    "read": "read the keys",
    "write": "write beside the keys",
    "connect": "connect to this machine",
    "signal": "send signals to the worker",
    "environment": "read the worker's environment",
}


class Sandbox:
    def __init__(self, kind, tools):
        self.kind = kind or ("sandbox-exec" if sys.platform == "darwin" else "bwrap")
        if self.kind not in KINDS:
            raise SystemExit(f"`sandbox` has to be one of {', '.join(KINDS)}")
        self.program = None if self.kind in ("none", "landlock") else shutil.which(self.kind)
        if self.kind in ("bwrap", "sandbox-exec") and not self.program:
            raise SystemExit(f"there is no {self.kind} here, so the compiler can't be kept from keys and network. On Debian and Ubuntu: apt install bubblewrap")
        self.reads = sorted({str(it) for it in (tools.rattle, *tools.loads, tools.hashes, tools.checked, tools.std, *(at for _, at in tools.logic))})

    def words(self, command, writes, reads=()):
        """The command, in the sandbox. It may change only the folders in `writes`, and also read those in `reads`."""
        writes, reads = [str(Path(it).resolve()) for it in writes], self.reads + [str(Path(it).resolve()) for it in reads]
        if self.kind == "bwrap":
            words = [self.program, "--unshare-all", "--die-with-parent", "--cap-drop", "ALL", "--proc", "/proc", "--dev", "/dev"]
            for it in SYSTEM:
                words += ["--ro-bind-try", it, it]
            words += [w for it in reads for w in ("--ro-bind", it, it)] + [w for it in writes for w in ("--bind", it, it)]
            # What is around them is in memory, which nobody would count.
            return [*words, "--remount-ro", "/dev", "--remount-ro", "/", "--", *command]
        if self.kind == "landlock":
            devices = ["/dev/zero", "/dev/urandom", "/dev/random"]
            confine = str(Path(__file__).resolve().parent / "confine.py")
            return [sys.executable, "-I", "-S", "-B", confine, *SYSTEM, *devices, *reads, "--", *writes, "/dev/null", "--", *command]
        if self.kind == "sandbox-exec":
            quoted = lambda paths: " ".join('(subpath "' + it.replace("\\", "\\\\").replace('"', '\\"') + '")' for it in paths)
            # A Mac's programs need too much of the system to list it all, so this hides where people and keys are.
            rules = f"""(version 1)(allow default)(deny network*)(deny signal)(allow signal (target same-sandbox))(deny file-write*)
(deny file-read-data (subpath "/Users") (subpath "/private/var/folders") (subpath "/private/tmp") (subpath "/Volumes"))
(allow file-read* file-read-data {quoted(reads + writes)})(allow file-write* {quoted(writes)} (literal "/dev/null"))"""
            return [self.program, "-p", rules, *command]
        return command

    def check(self, secret, folder):
        """Ends this program unless a command in the sandbox can work in its folder, and can do nothing of TRIES."""
        if self.kind == "none":
            print("WARNING: no sandbox. Take jobs only from people that you trust", file=sys.stderr, flush=True)
            return
        folder = Path(folder).resolve()
        with socket.create_server(("127.0.0.1", 0)) as here, subprocess.Popen(["/bin/sleep", "300"], env={"SECRET": "x"}) as other:

            def did(what):
                command = [sys.executable, "-I", "-S", "-B", "-c", PROBE, what, str(secret), str(folder), str(here.getsockname()[1]), str(other.pid)]
                return subprocess.run(self.words(command, [folder]), capture_output=True, text=True, timeout=120)

            try:
                Path(secret).read_bytes()
                good = did("work")
                if good.stdout != "did\n":
                    raise SystemExit(f"the sandbox {self.kind} doesn't work here: {(good.stderr or 'no word why')[-500:].strip()}")
                (folder / "tried").unlink()
                for what, words in TRIES.items():
                    if did(what).stdout == "did\n":
                        raise SystemExit(f"the sandbox {self.kind} lets the compiler {words}, so this worker doesn't start")
            finally:
                other.kill()
