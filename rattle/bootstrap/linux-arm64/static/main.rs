// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

//! Starts a Rattle program that `rattle arm64-link` wrote for a dynamic linker, inside a static executable.
//!
//! `static_image.py` checks that program and generates `payload.rs`. The program lies in this file as it lies in
//! memory, so nothing is copied: its pages only get their permissions and its addresses. No page is ever
//! writable and executable.

#![no_main]

#[cfg(with_shims)]
#[path = "../bootstrap/image/allocator.rs"]
mod allocator;
mod payload;
#[cfg(with_shims)]
#[path = "antt.shims"]
mod shims;

use std::ffi::{c_char, c_int, c_void};
use std::process::abort;
use std::ptr::null;
use std::sync::atomic::{AtomicPtr, Ordering::Relaxed};

#[cfg(with_shims)]
#[global_allocator]
static ALLOCATOR: allocator::Allocator = allocator::Allocator;

pub type Function = unsafe extern "C" fn();
type Strings = *const *const c_char;
type Main = unsafe extern "C" fn(c_int, Strings, Strings) -> c_int;

const PROT_READ: c_int = 1;
const PROT_WRITE: c_int = 2;
const PROT_EXEC: c_int = 4;

unsafe extern "C" {
    fn exit(status: c_int) -> !;
    fn mprotect(start: *mut c_void, length: usize, protection: c_int) -> c_int;
}

/// What libc passed to `main`. The count is an address here only to be stored like the other two.
static COUNT: AtomicPtr<c_void> = AtomicPtr::new(null::<c_void>().cast_mut());
static ARGUMENTS: AtomicPtr<*const c_char> = AtomicPtr::new(null::<*const c_char>().cast_mut());
static VARIABLES: AtomicPtr<*const c_char> = AtomicPtr::new(null::<*const c_char>().cast_mut());

#[unsafe(no_mangle)]
pub extern "C" fn main(count: c_int, arguments: Strings, variables: Strings) -> c_int {
    COUNT.store(std::ptr::without_provenance_mut(count as usize), Relaxed);
    ARGUMENTS.store(arguments.cast_mut(), Relaxed);
    VARIABLES.store(variables.cast_mut(), Relaxed);

    // The assembler wrote these bytes, so the compiler assumes nothing of them.
    let base = (&raw const payload::rattle_payload).cast_mut();
    unsafe {
        protect(base, payload::WRITABLE, PROT_READ | PROT_WRITE);
        for index in 0..payload::RELOCATIONS {
            let entry = base.add(payload::RELOCATION_TABLE).cast::<[usize; 3]>().add(index).read();
            base.add(entry[0]).cast::<usize>().write(base.addr() + entry[2]);
        }
        for (index, function) in payload::rattle_imports.iter().enumerate() {
            base.add(payload::IMPORT_TABLE).cast::<Function>().add(index).write(*function);
        }
        protect(base, payload::CODE, PROT_READ | PROT_EXEC);
        std::mem::transmute::<*mut u8, Function>(base.add(payload::ENTRY))();
    }
    abort()
}

unsafe fn protect(base: *mut u8, (start, length): (usize, usize), protection: c_int) {
    if unsafe { mprotect(base.add(start).cast(), length, protection) } != 0 {
        eprintln!("error: Linux refused to load this program: {}", std::io::Error::last_os_error());
        std::process::exit(1);
    }
}

/// The program calls this for libc's `__libc_start_main`, to have its own `main` called. libc has started
/// already, so the other arguments, which would come from a dynamic linker, are of no use.
#[unsafe(no_mangle)]
unsafe extern "C" fn rattle_start_main(program: Main) -> ! {
    let count = COUNT.load(Relaxed).addr() as c_int;
    unsafe { exit(program(count, ARGUMENTS.load(Relaxed), VARIABLES.load(Relaxed))) }
}
