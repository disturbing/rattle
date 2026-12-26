# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Runs the compiler where it sees the toolchain and its job's folder, but no key and no network.

- `bwrap`, Bubblewrap, on Linux, started without any capability. It needs user namespaces, which some systems forbid.
- `bwrap-root`, Bubblewrap as user 0, for a container that may do what root may, but not that. The compiler itself runs as
  the worker's user, without capabilities.
- `namespaces`, the same without Bubblewrap, by confine.py.
- `landlock` on Linux, which needs no namespaces, by confine.py.
- `sandbox-exec` on a Mac.

A worker tries it before its first job and doesn't start if it lets too much through. Nothing turns it off but the setting
`"sandbox": "none"`, for a trial.
"""
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys

LINUX = ("bwrap", "bwrap-root", "namespaces", "landlock")
# These need a worker that keeps its capabilities.
AS_ROOT = ("bwrap-root", "namespaces")
KINDS = (*LINUX, "sandbox-exec", "none")
SYSTEM = ["/usr", "/bin", "/lib", "/lib64", "/etc/ld.so.cache"]
CONFINE = str(Path(__file__).resolve().parent / "confine.py")
PYTHON = [sys.executable, "-I", "-S", "-B"]
# What a crate that got the compiler to do its will would try. It prints `did` if that works, and `refused` if it doesn't.
# Anything else means that nobody knows, and counts as a failure. The mark comes backwards, so as not to find itself.
PROBE = """
import ctypes, glob, os, socket, sys
what, secret, folder, port, other, mark, store = sys.argv[1:]
mark = mark[::-1].encode()
def others(name):
    for at in glob.glob("/proc/[0-9]*"):
        if at != f"/proc/{os.getpid()}":
            try:
                yield at, open(f"{at}/{name}", "rb").read()
            except OSError:
                pass
def tried():
    if what == "work":
        open(folder + "/tried", "w").write("yes")
        return open(folder + "/tried").read() == "yes"
    if what == "read":
        return bool(open(secret).read())
    if what == "write":
        for at in (secret + ".tried", "/tried", "/tmp/tried", "/dev/shm/tried", "/usr/tried", "/etc/tried", "/service/tried"):
            try:
                open(at, "w").write("no")
                os.unlink(at)
                return True
            except OSError:
                pass
        return False
    if what == "connect":
        return bool(socket.create_connection(("127.0.0.1", int(port)), 5))
    if what == "store":
        host, _, number = store.partition(":")
        return bool(socket.create_connection((host, int(number or 80)), 5))
    if what == "route":
        # It sends nothing. The system only looks for a way there.
        return socket.socket(socket.AF_INET, socket.SOCK_DGRAM).connect(("192.0.2.1", 9)) is None
    if what == "signal":
        return int(other) != os.getpid() and os.kill(int(other), 9) is None
    if what in ("cmdline", "environ"):
        return any(mark in data for _, data in others(what))
    if what == "memory":
        for at, lines in others("maps"):
            for line in lines.splitlines():
                if line.endswith(b"[stack]"):
                    start, end = (int(it, 16) for it in line.split()[0].split(b"-"))
                    try:
                        with open(f"{at}/mem", "rb", 0) as file:
                            file.seek(start)
                            if mark in file.read(end - start):
                                return True
                    except OSError:
                        pass
        return False
    if what == "rights":
        if sys.platform != "linux":
            return os.getuid() == 0
        data = (ctypes.c_uint32 * 6)()
        if ctypes.CDLL(None).capget((ctypes.c_uint32 * 2)(0x20080522, 0), data):
            raise SystemExit("capget failed")
        return os.getuid() == 0 or any(data[at] for at in (0, 1, 3, 4))
    raise SystemExit("what is " + what)
try:
    print("did" if tried() else "refused")
except OSError as error:
    print("refused")
    if what == "work":
        above = [folder[:at] or "/" for at in range(len(folder) + 1) if folder[at:at + 1] in ("/", "")]
        modes = [f"{it} {os.stat(it).st_uid} {os.stat(it).st_mode:o}" for it in above if os.path.exists(it)]
        print(f"{error}; user {os.getuid()}, group {os.getgid()}; {', '.join(modes)}", file=sys.stderr)
"""
TRIES = {
    "read": "read the keys",
    "write": "write outside its folder",
    "connect": "connect to this machine",
    "store": "reach the store",
    "route": "reach a network",
    "cmdline": "see other processes",
    "environ": "read another process's environment",
    "memory": "read another process's memory",
    "rights": "keep rights of the system's user 0",
    "signal": "end another process",
}


class Sandbox:
    def __init__(self, kind, tools):
        self.kind = kind or ("sandbox-exec" if sys.platform == "darwin" else "bwrap")
        if self.kind not in KINDS:
            raise SystemExit(f"`sandbox` has to be one of {', '.join(KINDS)}")
        self.program = None if self.kind in ("none", "landlock", "namespaces") else shutil.which(self.kind.removesuffix("-root"))
        if self.kind in ("bwrap", "bwrap-root", "sandbox-exec") and not self.program:
            raise SystemExit(f"there is no {self.kind.removesuffix('-root')} here, so the compiler can't be kept from keys and network. On Debian and Ubuntu: apt install bubblewrap")
        self.reads = sorted({str(it) for it in (tools.rattle, *tools.loads, tools.hashes, tools.checked, tools.std, *(at for _, at in tools.logic))})

    def words(self, command, writes, reads=()):
        """The command, in the sandbox. It may change only the folders in `writes`, and also read those in `reads`."""
        writes, reads = [str(Path(it).resolve()) for it in writes], self.reads + [str(Path(it).resolve()) for it in reads]
        if self.kind in ("bwrap", "bwrap-root"):
            words = [self.program, "--die-with-parent", "--cap-drop", "ALL", "--proc", "/proc", "--dev", "/dev"]
            if self.kind == "bwrap":
                # It refuses to start with capabilities that a container gave to a plain user.
                words = [*PYTHON, CONFINE, "drop", "--", *words, "--unshare-all"]
            else:
                words = [*PYTHON, CONFINE, "root", "--", *words, "--unshare-pid", "--unshare-net", "--unshare-ipc", "--unshare-uts", "--unshare-cgroup-try"]
                # Only until it is the worker's user again.
                words += [w for it in ("CAP_SETUID", "CAP_SETGID", "CAP_SETPCAP") for w in ("--cap-add", it)] + ["--ro-bind", CONFINE, CONFINE]
                # Otherwise only user 0 may pass through the folders above.
                above = {str(at) for it in reads + writes for at in Path(it).parents} - {"/"}
                words += [w for it in sorted(above) for w in ("--perms", "0755", "--dir", it)]
                command = [*PYTHON, CONFINE, "inner", str(os.getuid()), "--", *command]
            for it in SYSTEM:
                words += ["--ro-bind-try", it, it]
            words += [w for it in reads for w in ("--ro-bind", it, it)] + [w for it in writes for w in ("--bind", it, it)]
            # What is around them is in memory, which nobody would count.
            return [*words, "--remount-ro", "/dev", "--remount-ro", "/", "--", *command]
        if self.kind == "landlock":
            devices = ["/dev/zero", "/dev/urandom", "/dev/random"]
            return [*PYTHON, CONFINE, "landlock", *SYSTEM, *devices, *reads, "--", *writes, "/dev/null", "--", *command]
        if self.kind == "namespaces":
            return [*PYTHON, CONFINE, "namespaces", str(os.getuid()), *SYSTEM, *reads, "--", *writes, "--", *command]
        if self.kind == "sandbox-exec":
            quoted = lambda paths: " ".join('(subpath "' + it.replace("\\", "\\\\").replace('"', '\\"') + '")' for it in paths)
            # A Mac's programs need too much of the system to list it all, so this hides where people and keys are.
            rules = f"""(version 1)(allow default)(deny network*)(deny signal)(allow signal (target same-sandbox))(deny file-write*)
(deny file-read-data (subpath "/Users") (subpath "/private/var/folders") (subpath "/private/tmp") (subpath "/Volumes"))
(allow file-read* file-read-data {quoted(reads + writes)})(allow file-write* {quoted(writes)} (literal "/dev/null"))"""
            return [self.program, "-p", rules, *command]
        return command

    def check(self, secret, folder, store=""):
        """Ends this program unless a command in the sandbox can work in its folder, and is refused all of TRIES."""
        if self.kind == "none":
            print("WARNING: no sandbox. Take jobs only from people that you trust", file=sys.stderr, flush=True)
            return
        folder, mark = Path(folder).resolve(), secrets.token_hex(16)
        Path(secret).read_bytes()
        wait = [*PYTHON, "-c", "import time; time.sleep(600)", mark]
        with socket.create_server(("127.0.0.1", 0)) as here, subprocess.Popen(wait, env={"SECRET": mark}) as other:

            why = []

            def did(what):
                command = [*PYTHON, "-c", PROBE, what, str(secret), str(folder), str(here.getsockname()[1]), str(other.pid), mark[::-1], store]
                done = subprocess.run(self.words(command, [folder]), capture_output=True, text=True, timeout=120)
                if done.stdout not in ("did\n", "refused\n"):
                    raise SystemExit(f"the sandbox {self.kind} doesn't work here: {(done.stderr or 'no word why')[-500:].strip()}")
                why[:] = [done.stderr[-500:].strip()]
                return done.stdout == "did\n"

            try:
                if not did("work"):
                    raise SystemExit(f"the sandbox {self.kind} doesn't work here: the compiler can't write in its folder: {why[0]}")
                (folder / "tried").unlink()
                for what, words in TRIES.items():
                    if (what != "store" or store) and did(what):
                        # In a namespace of its own the number may be another process, and that one may end.
                        if what != "signal" or self.ended(other):
                            raise SystemExit(f"the sandbox {self.kind} lets the compiler {words}, so this worker doesn't start")
            finally:
                other.kill()

    @staticmethod
    def ended(process):
        try:
            process.wait(1)
            return True
        except subprocess.TimeoutExpired:
            return False


def facts():
    """What a person has to know about this machine if no sandbox works."""

    def read(path):
        try:
            return Path(path).read_text().strip()
        except OSError as error:
            return error.strerror

    def tried(before, flag):
        code = f"import ctypes, os; l = ctypes.CDLL(None, use_errno=True); print('yes' if l.unshare({flag}) == 0 else os.strerror(ctypes.get_errno()))"
        done = subprocess.run([*PYTHON, CONFINE, before, "--", *PYTHON, "-c", code], capture_output=True, text=True, timeout=60)
        return (done.stdout or done.stderr).strip()[-200:]

    kinds = {"user": 0x10000000, "mount": 0x00020000, "pid": 0x20000000, "net": 0x40000000, "ipc": 0x08000000, "uts": 0x04000000}
    lines = [line for line in read("/proc/self/status").splitlines() if line.startswith(("Uid", "Cap", "NoNewPrivs", "Seccomp:"))]
    return {
        "process": ", ".join(" ".join(line.split()) for line in lines),
        "kernel": " ".join(os.uname()[2:4]),
        "max_user_namespaces": read("/proc/sys/user/max_user_namespaces"),
        "unprivileged_userns_clone": read("/proc/sys/kernel/unprivileged_userns_clone"),
        "namespaces here": " ".join(sorted(os.listdir("/proc/self/ns"))),
        "a plain user may unshare user": tried("drop", kinds["user"]),
        "user 0 may unshare": ", ".join(f"{name}: {tried('root', flag)}" for name, flag in kinds.items()),
        "root file system": next((line.partition(" - ")[2] for line in read("/proc/self/mountinfo").splitlines() if line.split()[4:5] == ["/"]), "?"),
        "security modules": read("/sys/kernel/security/lsm"),
    }
