# windows-sdk

`check.py` compares what `../src/os/windows/` says about Windows with Windows itself. `std` for the Windows target calls Windows through the declarations in that folder, and the compiler and the prover take them as given (an `extern "win64"` block is assumed). Only this check can say that a declaration is the one that the header has.

## Run it

On Windows with Visual Studio Build Tools (C++) and Python 3:

    python check.py run

or, if the machine has no Python, anywhere with Python 3, and then on Windows:

    python check.py cpp sdk_check.cpp
    cl /nologo /EHsc /std:c++17 /utf-8 sdk_check.cpp && sdk_check.exe

It prints the compiler and SDK versions, one `FAIL` line for each thing that differs, then `N checks, M failed`, and exits with 1 if `M` is not 0. `VCVARS` names the `vcvars64.bat` that `run` uses.

On Linux, `python3 check.py errno` compares the `E...` numbers of `error.rt` with the host's.

## What it checks

| What | How |
|---|---|
| Each function of an `unsafe extern "win64"` block | The DLL that the file is named for (`kernel32.rt` is `kernel32.dll`) exports it, and the header's type for it (`decltype(&NAME)`) has the same number of parameters, and for each parameter and the result the same kind (pointer, signed or unsigned integer, other) and size. For a pointer it also compares the size of what it points to, unless the Rust side says `*mut u8`, or the header says `void` or a function. |
| Each `pub const` of `consts.rt` | Its value in the header, cut to the size of its type. |
| Each struct of `types.rt` | Its size and alignment, and the offset and size of every field, in the header's struct. `check.py` lays out the Rust struct itself, by the rules of `repr(C)`. |
| Handles (`handle.rt`) | 2,000 events, files and timers, and a pipe: each handle is a multiple of 4 and below 2^32. |
| The codes in `errno_of` | The number of each `ERROR_...` name that the comment above its arm gives, in the header. |
| The `E...` numbers of `error.rt` | On Linux (`check.py errno`), `errno.E...` of the host. |

## What it does not check

- `ProcessPrng` has no header. It is compared with the signature on Microsoft's page, which `check.py` has as text.
- Pointer against integer. A `Handle` or a `*mut u8` agrees with any pointer and with no integer. A `usize` agrees with a pointer (a callback that is passed as 0) as well as with an 8-byte integer, so it does not tell the two apart.
- What a `*mut u8` points to. The header's type can be a struct that the Rust side writes as bytes.
- A function's doc, its `safe` or `unsafe`, `#[unconfined]`, and the meaning of a result. These are by reading Microsoft's page, which each doc names.
- The rows of `errno_of` beyond their codes: which Linux number is the right one for a Windows code is a choice. The table follows Rust's `decode_error_kind` for Windows (`library/std/src/sys/io/error/windows.rs`) where that names the code, and reading Microsoft's pages for the rest.
- Another SDK or Windows version than the one that ran it (the output says which compiler and SDK), and 32-bit Windows, which `std` does not target.
