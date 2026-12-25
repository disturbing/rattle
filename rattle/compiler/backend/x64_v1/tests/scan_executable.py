#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""scan_executable.py FILE... fails if a Rattle program has an instruction that the first x86-64 processors lack.

It shares nothing with `x64_v1`, which does the same as it links: `objdump`, of LLVM or of GNU, reads the machine code,
and an instruction passes only if its name is in the list below. That matters most for LZCNT and TZCNT, which an older
processor takes for BSR and BSF: it gives other numbers and no error.

It reads the code of each function that the symbol table names, so the program must not be stripped. A program with an
image has Rattle's code in the section `.rattle.text`, and only that is scanned. The rest is Rust's and musl's code,
which asks the processor before it uses anything newer.
"""

import argparse
import re
import shutil
import subprocess
import sys

CONDITIONS = "a ae b be c e g ge l le na nae nb nbe nc ne ng nge nl nle no np ns nz o p pe po s z".split()

# Without the suffix for a size, which AT&T syntax adds.
KNOWN = {
    "adc", "add", "and", "bsf", "bsr", "bswap", "call", "cbw", "cdq", "cdqe", "cltd", "cltq", "cmp", "cmpxchg", "cqo",
    "cqto", "cwde", "cwtl", "dec", "div", "hlt", "idiv", "imul", "inc", "int3", "jmp", "lea", "leave", "lock", "mov",
    "movabs", "movsb", "movsbl", "movsbq", "movslq", "movswl", "movswq", "movsx", "movsxd", "movzbl", "movzbq", "movzwl",
    "movzwq", "movzx", "mul", "neg", "nop", "not", "or", "pause", "pop", "push", "ret", "rol", "ror", "sar", "sbb",
    "shl", "shr", "sub", "syscall", "test", "ud2", "xadd", "xchg", "xor",
    "popf", "popfq", "pushf", "pushfq",
    # SSE and SSE2, on one float or between the register files.
    "addsd", "addss", "cvtsd2ss", "cvtsi2sd", "cvtsi2ss", "cvtss2sd", "cvttsd2si", "cvttss2si", "divsd", "divss",
    "movd", "movmskpd", "movmskps", "movsd", "movss", "mulsd", "mulss", "pmovmskb", "sqrtsd", "sqrtss", "subsd", "subss",
    "ucomisd", "ucomiss",
    # SSE and SSE2, on vectors of floats.
    "addpd", "addps", "andnpd", "andnps", "andpd", "andps", "cvtdq2pd", "cvtdq2ps", "cvtpd2ps", "cvtps2pd", "cvttpd2dq",
    "cvttps2dq", "divpd", "divps", "maxpd", "maxps", "minpd", "minps", "movaps", "movups", "mulpd", "mulps", "orpd", "orps",
    "sqrtpd", "sqrtps", "subpd", "subps", "unpckhpd", "unpckhps", "unpcklpd", "unpcklps", "xorpd", "xorps",
    # SSE2, on vectors of whole numbers.
    "packssdw", "packsswb", "packuswb", "paddb", "paddd", "paddq", "paddsb", "paddsw", "paddusb", "paddusw", "paddw",
    "pand", "pandn", "pcmpeqb", "pcmpeqd", "pcmpeqw", "pcmpgtb", "pcmpgtd", "pcmpgtw", "pmaxsw", "pmaxub", "pminsw",
    "pminub", "pmulhuw", "pmulhw", "pmullw", "pmuludq", "por", "psadbw", "pshufd", "pshuflw", "pslld", "pslldq", "psllq",
    "psllw", "psrad", "psraw", "psrld", "psrldq", "psrlq", "psrlw", "psubb", "psubd", "psubq", "psubsb", "psubsw",
    "psubusb", "psubusw", "psubw", "punpckhbw", "punpckhdq", "punpckhqdq", "punpckhwd", "punpcklbw", "punpckldq",
    "punpcklqdq", "punpcklwd", "pxor",
}
# Comparisons of floats, whose last byte is part of the name.
KNOWN |= {f"cmp{it}{kind}" for it in ("eq", "lt", "le", "unord", "neq", "nlt", "nle", "ord") for kind in ("ps", "pd", "ss", "sd")}
KNOWN |= {f"{it}{condition}" for it in ("j", "set", "cmov") for condition in CONDITIONS}
SYMBOL = re.compile(r"^([0-9a-f]+) .{7} (\.text|\.rattle\.text)\s+([0-9a-f]+)\s+(?:\.hidden )?(.+)$")
CODE = re.compile(r"^\s*([0-9a-f]+):\s+(.*)$")
# These are data, though they lie among the code.
TABLES = re.compile(r"^_ignore_action$")


def is_known(word: str) -> bool:
    return word in KNOWN or word[-1:] in "bwlq" and word[:-1] in KNOWN


def scan(objdump: str, path: str) -> tuple[int, int, list[str]]:
    """How many functions and instructions it read, and what is wrong."""
    def run(*options: str) -> list[str]:
        return subprocess.run([objdump, *options, path], check=True, capture_output=True, text=True).stdout.splitlines()

    symbols = [found for found in map(SYMBOL.match, run("-t")) if found]
    section = ".rattle.text" if any(it[2] == ".rattle.text" for it in symbols) else ".text"
    ranges = []
    for it in symbols:
        start, size, name = int(it[1], 16), int(it[3], 16), it[4]
        if it[2] == section and size and not TABLES.match(name):
            ranges.append((start, start + size, name))
    ranges.sort()

    errors, at, count = [], 0, 0
    read = set()
    for line in run("-d", "--no-show-raw-insn", "-j", section):
        found = CODE.match(line)
        if not found:
            continue
        address = int(found[1], 16)
        while at < len(ranges) and address >= ranges[at][1]:
            at += 1
        if at == len(ranges):
            break
        start, _, name = ranges[at]
        if address < start:
            continue
        read.add(start)
        count += 1
        words = found[2].split()
        # `rex` is how GNU's objdump shows the prefix 0x40 where it changes nothing. LLVM's leaves it out.
        while words and words[0] in ("lock", "rep", "repz", "repne", "data16", "rex"):
            words = words[1:]
        if words and not is_known(words[0]):
            errors.append(f"{address:#x} in {name}: {' '.join(words)}")
    errors += [f"{start:#x}: nothing was read of {name}" for start, _, name in ranges if start not in read]
    return len(ranges), count, errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="+")
    parser.add_argument("--objdump", default=shutil.which("llvm-objdump") or shutil.which("objdump"))
    arguments = parser.parse_args()
    if not arguments.objdump:
        sys.exit("error: this needs objdump, from LLVM or binutils")

    status = 0
    for path in arguments.files:
        functions, count, errors = scan(arguments.objdump, path)
        if not functions or not count:
            errors.append("it names no function, so nothing was checked")
        for error in errors[:20]:
            print(f"{path}: {error}")
        if errors:
            print(f"{path}: {len(errors)} errors")
            status = 1
        else:
            print(f"{path}: ok ({count} instructions in {functions} functions)")
    return status


if __name__ == "__main__":
    sys.exit(main())
