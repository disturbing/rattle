// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! Whether this processor can run Rattle's code for x86-64-v3. Most instructions that an older one lacks end the
//! process with SIGILL. But it takes LZCNT and TZCNT for the older BSR and BSF, which give other numbers and no error.
//!
//! This is one function in plain x86-64 code that uses no library, no stack beyond 8 bytes and no thread local, so
//! that it can run before anything else has, on any system.

use core::arch::naked_asm;

/// SSE3, SSSE3, FMA, SSE4.1, SSE4.2, POPCNT, OSXSAVE and AVX, in ECX of leaf 1.
const LEAF_1_ECX: u32 = 1 | 1 << 9 | 1 << 12 | 1 << 19 | 1 << 20 | 1 << 23 | 1 << 27 | 1 << 28;
/// BMI1, AVX2 and BMI2, in EBX of leaf 7.
const LEAF_7_EBX: u32 = 1 << 3 | 1 << 5 | 1 << 8;
/// LZCNT, in ECX of leaf 0x8000_0001.
const EXTENDED_ECX: u32 = 1 << 5;
/// The system saves the registers of SSE and of AVX.
const SAVED: u32 = 0b110;

/// Returns 0 if the machine has all that `FEATURES` in compiler/backend/refinement/assembly/specs/Features.antt lists
/// and its system saves AVX's registers, 1 if not, and 2 if not and it is a virtual machine, which may be hiding them.
#[unsafe(naked)]
pub extern "C" fn lacks_version_3() -> u32 {
    naked_asm!(
        // Both systems' calling conventions want `rbx` back. The others that change here are free in both.
        "push rbx",
        "xor r9d, r9d",
        "xor eax, eax",
        "cpuid",
        "mov r8d, eax",
        "mov eax, 1",
        "xor ecx, ecx",
        "cpuid",
        "mov r9d, ecx",
        "and ecx, {leaf_1}",
        "cmp ecx, {leaf_1}",
        "jne 2f",
        // OSXSAVE is there, so this is too.
        "xor ecx, ecx",
        "xgetbv",
        "and eax, {saved}",
        "cmp eax, {saved}",
        "jne 2f",
        "cmp r8d, 7",
        "jb 2f",
        "mov eax, 7",
        "xor ecx, ecx",
        "cpuid",
        "and ebx, {leaf_7}",
        "cmp ebx, {leaf_7}",
        "jne 2f",
        "mov eax, 0x80000000",
        "cpuid",
        "cmp eax, 0x80000001",
        "jb 2f",
        "mov eax, 0x80000001",
        "cpuid",
        "test ecx, {extended}",
        "jz 2f",
        "xor eax, eax",
        "pop rbx",
        "ret",
        // The top bit of leaf 1's ECX says that this is a virtual machine.
        "2:",
        "shr r9d, 31",
        "lea eax, [r9 + 1]",
        "pop rbx",
        "ret",
        leaf_1 = const LEAF_1_ECX,
        leaf_7 = const LEAF_7_EBX,
        extended = const EXTENDED_ECX,
        saved = const SAVED,
    )
}
