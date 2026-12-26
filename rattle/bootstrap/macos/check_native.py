#!/usr/bin/env python3
"""Run ARM64 engine regressions through the installed Rattle driver, without a network."""
from pathlib import Path
import argparse
import select
import signal
import subprocess as sp
import tempfile

from check_frames import check_frames

TESTS = Path(__file__).resolve().parent / 'tests'

# An unproved build's `as` keeps the low bits, as in Rust, through these items of `core` (#943). The minimal
# fixture cores predate that, so each gets them here.
CASTS = '''
#[intrinsic = "truncating_cast"]
#[lang = "truncating_cast"]
pub fn truncating_cast<From, To>(value: From) -> To;
#[intrinsic = "rounding_cast"]
#[lang = "rounding_cast"]
pub fn rounding_cast<From, To>(value: From) -> To;
#[intrinsic = "saturating_cast"]
#[lang = "saturating_cast"]
pub fn saturating_cast<From, To>(value: From) -> To;
#[lang = "float_cast"]
pub trait FloatCast<To> {
    fn cast(self) -> To;
}
impl FloatCast<f32> for f32 {
    fn cast(self) -> f32 { self }
}
impl FloatCast<f64> for f32 {
    fn cast(self) -> f64 { rounding_cast(self) }
}
impl FloatCast<f32> for f64 {
    fn cast(self) -> f32 { rounding_cast(self) }
}
impl FloatCast<f64> for f64 {
    fn cast(self) -> f64 { self }
}
'''


def private_io_test(source):
    # Use a private file. The bundled test writes to a fixed name under /tmp.
    data = source.read_text().replace('struct Big {', '#[derive(Drop)]\nstruct Big {')
    marker = 'let path: [u8; 27] = ['
    start = data.index(marker) + len(marker)
    end = data.index('];', start)
    name = b'rattle_codegen_scratch.tmp\0'
    assert len(name) == 27
    return data[:start] + ', '.join(map(str, name)) + data[end:]


def check(compiler, folder, suite, args, expected, stdout):
    lib = TESTS / ('features' if suite == 'registers' else suite)
    main = lib / 'app/src/main.rt'
    if suite == 'features':
        code = private_io_test(main)
        main = folder / 'main.rt'
        main.write_text(code)
    if suite == 'registers':
        main = TESTS / 'registers/main.rt'
    core = lib / 'core/src/lib.rt'
    # These minimal fixtures originally targeted the older stage-0 frontend.
    text = core.read_text().replace(
        'spawn_thread(entry: fn(*mut u8), arg: *mut u8, stack: usize)',
        'spawn_thread<T>(entry: unsafe fn(*mut T), arg: *mut T, stack: u64)')
    # Declaring the prelude makes the crate `core`, which alone may declare an intrinsic.
    prelude = 'pub mod prelude {}' if suite == 'smoke' else 'pub mod prelude { pub use crate::Drop; }'
    core = folder / 'core.rt'
    core.write_text(f'#[lang = "prelude"] {prelude}\n' + text + CASTS)
    binary = folder / suite
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', 'core,std',
            f'core={core}', f'std={lib}/std/src/lib.rt,core',
            f'app={main},core,std'], cwd=folder, check=True, timeout=90)
    sp.run(['codesign', '--verify', binary], cwd=folder, check=True)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if (run.returncode, run.stdout) != (expected, stdout):
        raise SystemExit(f'{suite} {args}: exit={run.returncode}, {run.stdout!r}, {run.stderr!r}')
    print(f'{suite} {args[0]} OK', flush=True)


def check_remainder(compiler, folder, args):
    """The remainder of floats, with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    binary = folder / 'remainder'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/remainder/src/main.rt,core,os,std'], cwd=folder, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 55:
        raise SystemExit(f'remainder {args}: exit={run.returncode}, {run.stderr!r}')
    print(f'remainder {args[0]} OK', flush=True)


def check_sockets(compiler, folder, args):
    """Socket addresses, which have Linux's bytes in a program, with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    binary = folder / 'sockets'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/sockets/src/main.rt,core,os,std'], cwd=folder, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'sockets {args}: check {run.returncode} failed, {run.stderr!r}')
    print(f'sockets {args[0]} OK', flush=True)


def check_thread_stack(compiler, folder, args):
    """Stack sizes that a thread asks for, with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    binary = folder / 'thread_stack'
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
            f'app={TESTS}/thread_stack/src/main.rt,core,os,std'], cwd=folder, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'thread_stack {args}: check {run.returncode} failed, {run.stderr!r}')
    print(f'thread_stack {args[0]} OK', flush=True)


def check_casts(compiler, folder, args):
    """Casts to and from 128 bits, in both dialects, with the real library."""
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    for source in ('main.rt', 'rust.rs'):
        binary = folder / 'casts'
        sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
                '--crate-name', 'app', '--output', binary, '--library-crates', ','.join(crates),
                *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items()),
                f'app={TESTS}/casts/src/{source},core,os,std'], cwd=folder, check=True, timeout=90)
        run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
        if run.returncode != 55:
            raise SystemExit(f'casts {source} {args}: section {run.returncode - 1} differs from rustc, {run.stderr!r}')
        print(f'casts {source} {args[0]} OK', flush=True)


def check_many_variants(compiler, folder, args):
    """An enum with a variant whose number has more than 16 bits, and tags that aren't the numbers."""
    last = 65536
    source, binary = folder / 'many.rt', folder / 'many'
    source.write_text('#[repr(u32)]\nenum Many { V0 = 1, ' + ', '.join(f'V{it}' for it in range(1, last + 1)) + f''' }}

#[inline(never)]
fn last(it: &Many) -> bool {{
    match it {{ Many::V{last} => true, _ => false }}
}}

fn main() {{
    std::process::exit(if last(&Many::V{last}) && !last(&Many::V0) && !last(&Many::V1) {{ 42 }} else {{ 1 }});
}}
''')
    sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
            '--crate-name', 'app', '--output', binary, *library_crates(),
            f'app={source},core,os,std'], cwd=folder, check=True, timeout=90)
    run = sp.run([binary], cwd=folder, capture_output=True, timeout=30)
    if run.returncode != 42:
        raise SystemExit(f'many_variants {args}: exit={run.returncode}, {run.stderr!r}')
    print(f'many_variants {args[0]} OK', flush=True)


C_POINTERS = TESTS / 'c_pointers'


def library_crates():
    lib = TESTS.parents[2] / 'library'
    crates = {'core': '', 'os': ',core', 'global': ',core', 'access': ',core,os',
              'alloc': ',core,global', 'heap': ',core,os,access,alloc',
              'std': ',core,os,access,heap,global,alloc'}
    return ['--library-crates', ','.join(crates),
            *(f'{name}={lib}/{name}/src/lib.rt{uses}' for name, uses in crates.items())]


# Each program in tests/c_pointers/src: whether it calls abi.c, its exit status and what it prints.
C_POINTER_PROGRAMS = {
    'dlsym': (False, 0, b'7\n'),
    'qsort': (False, 0, b'1 2 3 4\n'),
    'own': (False, 0, b'42\n'),
    'panic': (False, -signal.SIGILL, b''),
    'main': (True, 42, b''),
    'threads': (True, 42, b''),
    'late': (True, 42, b''),
}


def build_c_half(folder):
    dylib = folder / 'libabi.dylib'
    sp.run(['clang', '-O2', '-Wall', '-Wextra', '-Werror', '-dynamiclib', '-o', dylib,
            C_POINTERS / 'abi.c'], check=True, timeout=90)
    return dylib


def run_c_pointer_program(name, how, binary):
    _, status, stdout = C_POINTER_PROGRAMS[name]
    run = sp.run([binary], capture_output=True, timeout=60)
    if (run.returncode, run.stdout) != (status, stdout):
        raise SystemExit(f'c_pointers {name} {how}: exit={run.returncode}, {run.stdout!r}, {run.stderr!r}')


def check_c_pointers(compiler, folder, args):
    """Pointers of an `extern "C" fn` type, between our code and a C compiler's, with the real library."""
    dylib = build_c_half(folder)
    binary = folder / 'c_pointers'

    def build(name, image):
        return sp.run([compiler, 'build', '--unproved', '--target', 'arm64-macos', *args,
                       *(['--image', image] if image else []),
                       '--crate-name', 'app', '--output', binary, *library_crates(),
                       f'app={C_POINTERS}/src/{name}.rt,core,os,std'], cwd=folder, capture_output=True, timeout=180)

    for name, (uses_c, _, _) in C_POINTER_PROGRAMS.items():
        built = build(name, dylib if uses_c else None)
        if built.returncode != 0:
            raise SystemExit(f'c_pointers {name} {args}: {built.stderr.decode()}')
        run_c_pointer_program(name, args, binary)
    refused = build('win64', None)
    if refused.returncode == 0 or b"which ARM64 doesn't have" not in refused.stderr:
        raise SystemExit(f'c_pointers win64 {args}: {refused.returncode}, {refused.stderr!r}')
    # The path is in the header, which has one page. A longer one was written over what comes after it.
    # The second one fits, but not with the rest of the header.
    for length in (20000, 16300):
        refused = build('main', '/' * length)
        if refused.returncode == 0 or b'the path of `--image` is too long' not in refused.stderr or binary.exists():
            raise SystemExit(f'c_pointers with a long --image {args}: {refused.returncode}, {refused.stderr!r}')
    print(f'c_pointers {args[0]} OK', flush=True)


def check_c_pointers_again(compiler, folder):
    """The same in a session that links again after each edit, some of which change only what a pointer
    points to."""
    dylib = build_c_half(folder)
    source, binary = folder / 'edited.rt', folder / 'edited'
    texts = {name: (C_POINTERS / f'src/{name}.rt').read_text() for name in C_POINTER_PROGRAMS}
    down = texts['qsort'].replace('*a - *b', '*b - *a')
    other = texts['qsort'].replace('fn main', 'extern "C" fn other(a: *const i32, b: *const i32) -> i32 '
                                   '{ unsafe { *b - *a } }\n\nfn main').replace('4, 4, by)', '4, 4, other)')
    plain = 'use std::println;\n\nfn main() { println!("plain"); }\n'
    up_out, down_out = (0, b'1 2 3 4\n'), (0, b'4 3 2 1\n')
    sessions = [
        ([], [(plain, (0, b'plain\n')), (texts['qsort'], up_out), (down, down_out), (texts['qsort'], up_out),
              (other, down_out), (texts['own'], (0, b'42\n')), (plain, (0, b'plain\n')),
              (texts['dlsym'], (0, b'7\n'))]),
        (['--image', dylib], [(texts['main'], (42, b'')), (texts['threads'], (42, b'')),
                              (texts['main'], (42, b''))]),
    ]
    for flags, rounds in sessions:
        source.write_text(rounds[0][0])
        with sp.Popen([compiler, 'build', '--unproved', '--incremental', '--target', 'arm64-macos', *flags,
                       '--crate-name', 'app', '--output', binary, *library_crates(),
                       f'app={source},core,os,std'], stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.DEVNULL) as session:
            try:
                for index, (text, expected) in enumerate(rounds):
                    if index > 0:
                        source.write_text(text)
                        session.stdin.write(b'\n')
                        session.stdin.flush()
                    if not select.select([session.stdout], [], [], 180)[0]:
                        raise SystemExit(f'c_pointers --incremental: round {index} takes too long')
                    status = session.stdout.readline()
                    if status != b'ok\n':
                        raise SystemExit(f'c_pointers --incremental: round {index} gave {status!r}')
                    run = sp.run([binary], capture_output=True, timeout=60)
                    if (run.returncode, run.stdout) != expected:
                        raise SystemExit(f'c_pointers --incremental: round {index}: exit={run.returncode}, '
                                         f'{run.stdout!r}, {run.stderr!r}')
            finally:
                session.stdin.close()
                if session.poll() is None:
                    session.terminate()
    print('c_pointers --incremental OK', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('compiler', type=Path)
    compiler = parser.parse_args().compiler.resolve()
    with tempfile.TemporaryDirectory() as temp:
        for args in (['--baseline'], ['-O3', '--whole-program', '--no-fallback']):
            check(compiler, Path(temp), 'smoke', args, 55, b'Hello from native Rattle ARM64 on macOS!\n')
            check(compiler, Path(temp), 'features', args, 0, b'ALL 7 SUITES PASSED OK!\n')
            check(compiler, Path(temp), 'registers', args, 0, b'')
            check_remainder(compiler, Path(temp), args)
            check_sockets(compiler, Path(temp), args)
            check_thread_stack(compiler, Path(temp), args)
            check_casts(compiler, Path(temp), args)
            check_many_variants(compiler, Path(temp), args)
            check_c_pointers(compiler, Path(temp), args)
            check_frames([compiler], temp, *args)
        check_c_pointers_again(compiler, Path(temp))


if __name__ == '__main__':
    main()
