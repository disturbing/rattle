# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Gives a command fewer rights, or root's for a moment, and then runs it. sandbox.py puts these together.

  confine.py drop -- COMMAND...                                without any capability
  confine.py root -- COMMAND...                                as user 0, which takes the capability to change users
  confine.py inner USER -- COMMAND...                          as USER without any capability, with the filter below
  confine.py landlock READ... -- WRITE... -- COMMAND...        sees only these paths, by Landlock, with the filter
  confine.py namespaces USER READ... -- WRITE... -- COMMAND... the same by namespaces of its own. It has to start as user 0

The seccomp filter refuses sockets, signals to other processes and what could get around the rest. Whatever goes wrong here
ends this program, and the command doesn't run.
"""
import ctypes
import os
import platform
import struct
import sys

LIBC = ctypes.CDLL(None, use_errno=True)
CREATE, ADD, RESTRICT = 444, 445, 446
READ_FILE, READ_ALL = 1 | 4, 1 | 4 | 8  # execute, read files and list folders
# By their numbers on x86-64.
REFUSED = {
    "socket": 41, "connect": 42, "bind": 49, "kill": 62, "chmod": 90, "fchmod": 91, "chown": 92, "fchown": 93, "lchown": 94,
    "ptrace": 101, "rt_sigqueueinfo": 129, "mount": 165, "tkill": 200, "tgkill": 234, "add_key": 248, "request_key": 249,
    "keyctl": 250, "fchownat": 260, "fchmodat": 268, "unshare": 272, "rt_tgsigqueueinfo": 297, "perf_event_open": 298,
    "setns": 308, "process_vm_readv": 310, "process_vm_writev": 311, "bpf": 321, "userfaultfd": 323,
    "pidfd_send_signal": 424, "io_uring_setup": 425, "io_uring_enter": 426, "io_uring_register": 427, "pidfd_open": 434,
    "pidfd_getfd": 438, "process_madvise": 440, "fchmodat2": 452,
}  # fmt: skip


def call(what, *arguments):
    found = LIBC.syscall(ctypes.c_long(what), *arguments)
    if found < 0:
        raise SystemExit(f"confine: {os.strerror(ctypes.get_errno())}")
    return found


def need(found, what):
    if found < 0:
        raise SystemExit(f"confine: {what}: {os.strerror(ctypes.get_errno())}")


def prctl(what, *arguments):
    return LIBC.prctl(ctypes.c_int(what), *(ctypes.c_ulong(it) for it in (*arguments, 0, 0, 0, 0)[:4]))


def capabilities():
    """What this process may have and use, as a number."""
    data = (ctypes.c_uint32 * 6)()
    need(LIBC.capget((ctypes.c_uint32 * 2)(0x20080522, 0), data), "capget")
    return data[0] | data[1] | (data[3] | data[4]) << 32


def drop(user=None):
    """Gives up all capabilities for good, and becomes `user`."""
    for it in range(64):
        prctl(24, it)  # From the bounding set, which only some may change.
    if user is not None:
        os.setgroups([])
        os.setresgid(user, user, user)
        os.setresuid(user, user, user)
    prctl(47, 4)  # the ambient ones, which older kernels don't have
    need(LIBC.capset((ctypes.c_uint32 * 2)(0x20080522, 0), (ctypes.c_uint32 * 6)()), "capset")
    if capabilities():
        raise SystemExit("confine: some capabilities stay")


def become_root():
    try:
        os.setresgid(0, 0, 0)
        os.setresuid(0, 0, 0)
    except OSError as error:
        raise SystemExit(f"confine: can't become user 0: {error}")


def namespaces(user, reads, writes, command):
    """Like Bubblewrap as root, but it moves its root over the old one, which also works where `pivot_root` doesn't."""
    read_only, no_setuid, no_devices, again, bind, move, all_below, private = 1, 2, 4, 32, 4096, 8192, 16384, 1 << 18

    def mount(source, target, kind, flags, data=None):
        words = [it and it.encode() for it in (source, target, kind)]
        need(LIBC.mount(*words, ctypes.c_ulong(flags), data and data.encode()), f"mount {target}")

    here, root = os.getcwd(), "/tmp"
    # Mounts, processes, network, messages between processes, the host's name.
    need(LIBC.unshare(0x00020000 | 0x20000000 | 0x40000000 | 0x08000000 | 0x04000000), "unshare")
    mount("none", "/", None, all_below | private)
    devices = ["/dev/null", "/dev/zero", "/dev/urandom", "/dev/random"]
    # Opened now, as the new root may cover some.
    found = [(it, os.open(it, os.O_PATH | os.O_CLOEXEC), how) for how, paths in enumerate((reads, writes, devices)) for it in paths if os.path.exists(it)]
    mask = os.umask(0o022)
    mount("tmpfs", root, "tmpfs", no_setuid | no_devices, "mode=755,size=1m")
    for path, at, how in found:
        target = root + path
        if os.path.isdir(f"/proc/self/fd/{at}"):
            os.makedirs(target, exist_ok=True)
        else:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if not os.path.exists(target):
                open(target, "w").close()
        # Without what is mounted below it.
        mount(f"/proc/self/fd/{at}", target, None, bind)
        mount(None, target, None, bind | again | no_setuid | (read_only | no_devices, no_devices, 0)[how])
        os.close(at)
    os.mkdir(root + "/proc")
    os.umask(mask)
    mount(None, root, None, bind | again | read_only | no_setuid | no_devices)
    os.chdir(root)
    mount(".", "/", None, move)
    os.chroot(".")
    os.chdir(here if os.path.isdir(here) else "/")

    def wait(child):
        while True:
            pid, code = os.wait()
            if pid == child:
                code = os.waitstatus_to_exitcode(code)
                os._exit(code if code >= 0 else 128 - code)

    # The first process of the new namespace only waits, as signals work differently for it.
    child = os.fork()
    if child:
        wait(child)
    try:
        # The compiler finds out by this which build it is. It shows only what runs in here.
        mount("proc", "/proc", "proc", read_only | no_setuid | no_devices | 8)
        drop(user)
        need(prctl(1, 9), "prctl")  # It ends with its parent.
        seccomp()
        child = os.fork()
        if child:
            wait(child)
        os.execv(command[0], command)
    except BaseException as error:
        print(error, file=sys.stderr, flush=True)
        os._exit(125)


def landlock(reads, writes):
    version = LIBC.syscall(ctypes.c_long(CREATE), None, ctypes.c_size_t(0), ctypes.c_uint(1))
    if version < 1:
        raise SystemExit(f"confine: this kernel gives no Landlock: {os.strerror(ctypes.get_errno())}")
    rights = 13 + (version >= 2) + (version >= 3) + (version >= 5)
    every = (1 << rights) - 1
    # From version 6 it also keeps signals and nameless sockets inside.
    wanted = struct.pack("QQQ", every, 0, 3) if version >= 6 else struct.pack("Q", every)
    rules = call(CREATE, wanted, ctypes.c_size_t(len(wanted)), ctypes.c_uint(0))
    of_files = every & (1 | 2 | 4 | 1 << 14)
    for paths, folder, file in ((reads, READ_ALL, READ_FILE), (writes, every, of_files)):
        for path in paths:
            try:
                at = os.open(path, os.O_PATH | os.O_CLOEXEC)
            except FileNotFoundError:
                continue
            call(ADD, ctypes.c_int(rules), ctypes.c_int(1), struct.pack("=Qi", folder if os.path.isdir(path) else file, at), ctypes.c_uint(0))
            os.close(at)
    need(prctl(38, 1), "no new privileges")
    call(RESTRICT, ctypes.c_int(rules), ctypes.c_uint(0))
    os.close(rules)


def seccomp():
    need(prctl(38, 1), "no new privileges")
    load, equal, least, give = 0x20, 0x15, 0x35, 0x06
    allow, refuse, end = 0x7FFF0000, 0x00050001, 0x80000000
    numbers = sorted(REFUSED.values())
    # Another processor's calls end the process, and those of x32 are refused.
    steps = [(load, 0, 0, 4), (equal, 1, 0, 0xC000003E), (give, 0, 0, end), (load, 0, 0, 0), (least, len(numbers) + 1, 0, 0x40000000)]
    steps += [(equal, len(numbers) - at, 0, number) for at, number in enumerate(numbers)]
    steps += [(give, 0, 0, allow), (give, 0, 0, refuse)]
    code = ctypes.create_string_buffer(b"".join(struct.pack("HBBI", *step) for step in steps))
    program = ctypes.create_string_buffer(struct.pack("HxxxxxxQ", len(steps), ctypes.addressof(code)))
    if LIBC.prctl(22, 2, program, 0, 0):
        raise SystemExit(f"confine: this kernel takes no filter: {os.strerror(ctypes.get_errno())}")


def main():
    if platform.machine() != "x86_64" or sys.platform != "linux":
        raise SystemExit("confine: only for x86-64 Linux")
    what, rest = sys.argv[1], sys.argv[2:]
    first = rest.index("--")
    given, command = rest[:first], rest[first + 1 :]
    if what in ("landlock", "namespaces"):
        second = command.index("--")
        writes, command = command[:second], command[second + 1 :]
    if what == "drop":
        drop()
    elif what == "root":
        become_root()
    elif what == "inner":
        drop(int(given[0]))
        seccomp()
    elif what == "landlock":
        drop()
        landlock(given, writes)
        seccomp()
    elif what == "namespaces":
        become_root()
        namespaces(int(given[0]), given[1:], writes, command)
    else:
        raise SystemExit(f"confine: what is {what}?")
    os.execv(command[0], command)


if __name__ == "__main__":
    main()
