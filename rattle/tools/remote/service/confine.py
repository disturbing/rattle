# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""confine.py READ... -- WRITE... -- COMMAND...: runs a command that sees only these paths, and has no network.

For Linux where Bubblewrap can't make its namespaces. Landlock limits the files, and a seccomp filter refuses sockets,
signals to other processes and what could get around either. It ends without running the command if the kernel has no Landlock.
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
    if LIBC.prctl(38, 1, 0, 0, 0):  # no new privileges
        raise SystemExit("confine: prctl failed")
    call(RESTRICT, ctypes.c_int(rules), ctypes.c_uint(0))
    os.close(rules)


def seccomp():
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
    rest = sys.argv[1:]
    first = rest.index("--")
    second = rest.index("--", first + 1)
    command = rest[second + 1 :]
    landlock(rest[:first], rest[first + 1 : second])
    seccomp()
    os.execv(command[0], command)


if __name__ == "__main__":
    main()
