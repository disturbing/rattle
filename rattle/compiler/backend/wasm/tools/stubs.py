# Added by d-rattle. stubs.py MODULE CALLEES NAMES SURVEYED: names the program's functions that have no code in
# MODULE, and exits with 1 if there are any.
#
# `Bodies.stub` is what such a function gets: it calls the host's first function, `overflow`. CALLEES has the
# program's functions in the module's order, from function 9 on, after the host's six and the three helpers; its
# last function is the entry. NAMES has `ID NAME` lines from `listing names`. SURVEYED has the functions for which
# the survey found no code: it asks the bootstrap x86-64 backend, and doesn't list what such a function calls.
import re, sys

STUB = bytes([0, 0x10, 0, 0x00, 0x0b])  # no locals; call 0; unreachable; end
HELPERS = 3


def number(data, at):
    value = shift = 0
    while True:
        byte = data[at]
        at += 1
        value |= (byte & 127) << shift
        shift += 7
        if byte < 128:
            return value, at


def bodies(data):
    if data[:8] != b"\0asm\1\0\0\0":
        sys.exit("error: not a WebAssembly module")
    at = 8
    while at < len(data):
        section = data[at]
        size, at = number(data, at + 1)
        if section == 10:
            count, here = number(data, at)
            for _ in range(count):
                length, here = number(data, here)
                yield data[here:here + length]
                here += length
            return
        at += size
    sys.exit("error: the module has no code")


module, callees, names, surveyed = sys.argv[1:]
own = list(bodies(open(module, "rb").read()))[HELPERS:-1]
callees = open(callees, encoding="utf-8").read().splitlines()
if len(own) != len(callees):
    sys.exit(f"error: the module has {len(own)} functions of the program, and {len(callees)} are listed")
names = dict(line.rstrip("\n").split(" ", 1) for line in open(names, encoding="utf-8"))
ids = lambda text: re.search(r"callee (\d+)", text)[1]
surveyed = {ids(line) for line in open(surveyed, encoding="utf-8")}
found = [ids(callee) for body, callee in zip(own, callees) if body == STUB]
for it in dict.fromkeys(found):
    why = ("this backend has no code for it, or the survey left out what it calls, since Rattle's bootstrap backend "
           "has no code for it" if it in surveyed else "this backend has no code for it")
    print(f"the program reaches {names.get(it, 'function ' + it)}: {why}")
sys.exit(1 if found else 0)
