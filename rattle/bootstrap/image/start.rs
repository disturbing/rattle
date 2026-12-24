// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! The first instructions of the process. build_image in ../steps.sh makes `rattle_entry` the executable's entry, and
//! a static executable has no loader, so nothing runs before them: not musl's start, no constructor, no allocator and
//! nothing of antt's or Rattle's.

use crate::processor::lacks_version_3;
use core::arch::naked_asm;

unsafe extern "C" {
    /// Musl's.
    fn _start();
}

static MESSAGE: [u8; 182] =
    *b"error: this build of rattle needs AVX2, BMI1, BMI2, LZCNT, FMA and POPCNT, which this processor or its system lacks. Run the installer again: it picks the build for such processors.\n";

/// Follows it in a virtual machine.
static HINT: [u8; 88] =
    *b"This is a virtual machine, which may be hiding them. With QEMU, `-cpu host` shows them.\n";

/// The 14 bytes after the first jump mark this entry, and the second jump is 16 bytes in. Rattle's link for older
/// processors (compiler/cli/rattle_x64_v1) looks for them, and makes that jump the entry.
#[unsafe(naked)]
#[unsafe(no_mangle)]
extern "C" fn rattle_entry() -> ! {
    naked_asm!(
        "jmp 3f",
        ".ascii \"rattle-x64-v3 \"",
        "jmp {start}",
        // Musl's start wants `rsp` and `rdx` as they are.
        "3:",
        "mov r10, rdx",
        "call {lacks}",
        "mov rdx, r10",
        "test eax, eax",
        "jz {start}",
        "mov r12d, eax",
        // write(2, MESSAGE)
        "mov eax, 1",
        "mov edi, 2",
        "lea rsi, [rip + {message}]",
        "mov edx, {message_len}",
        "syscall",
        "cmp r12d, 2",
        "jne 4f",
        "mov eax, 1",
        "mov edi, 2",
        "lea rsi, [rip + {hint}]",
        "mov edx, {hint_len}",
        "syscall",
        // exit_group(1)
        "4:",
        "mov eax, 231",
        "mov edi, 1",
        "syscall",
        "ud2",
        start = sym _start,
        lacks = sym lacks_version_3,
        message = sym MESSAGE,
        message_len = const MESSAGE.len(),
        hint = sym HINT,
        hint_len = const HINT.len(),
    )
}
