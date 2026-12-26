// Copyright 2026 d-rattle contributors
// SPDX-License-Identifier: Apache-2.0

//! The DLL of stack.rt: `rustc -O --crate-type cdylib --crate-name first_run stack.rs`.

use std::hint::black_box;

#[inline(never)]
fn deeper<const FRAME: usize>(start: usize, bytes: usize) -> usize {
    let mut frame = [0u8; FRAME];
    let here = black_box(&mut frame).as_ptr() as usize;
    let used = start - here;
    let most = if used < bytes { deeper::<FRAME>(start, bytes) } else { used };
    // The frame is needed after the call, so that the call can't become a jump.
    most + black_box(&frame)[FRAME / 2] as usize
}

fn from_here<const FRAME: usize>(bytes: u64) -> u64 {
    let start = 0u8;
    deeper::<FRAME>(black_box(&start) as *const u8 as usize, bytes as usize) as u64
}

#[no_mangle]
pub extern "C" fn use_stack_small(bytes: u64) -> u64 {
    from_here::<1024>(bytes)
}

#[no_mangle]
pub extern "C" fn use_stack_large(bytes: u64) -> u64 {
    from_here::<262144>(bytes)
}
