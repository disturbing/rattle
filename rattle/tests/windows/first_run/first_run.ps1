# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0

# first_run.ps1 -Build DIR -Expected FILE [-Work DIR]
#
# What was only read, and not measured, of `std` and of the runtime for Windows. DIR holds rattle.exe, rattle_host.dll and std\
# (what bootstrap/windows.sh writes). FILE is what watch.rt prints on Linux. Needs rustc, for the DLL.
#
#   watch     files: under their own lock, opened to append, made read-only, deleted. Each line that isn't Linux's is a finding
#   console   standard output and a copy of its descriptor in a real console
#   stack     code of a DLL that uses up a spawned thread's stack. The process has to end
#
# A difference in the first two is printed and is no failure. The exit code is 1 if a stack was overrun and the program went on, or if
# something could not be built or run at all.
param([Parameter(Mandatory)][string]$Build, [Parameter(Mandatory)][string]$Expected, [string]$Work = "$env:TEMP\first-run")
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$rattle = (Resolve-Path "$Build\rattle.exe").Path
$std = (Resolve-Path "$Build\std").Path
$Expected = (Resolve-Path $Expected).Path
New-Item -ItemType Directory -Path $Work | Out-Null
$work = (Resolve-Path $Work).Path
$names = 'core', 'os', 'access', 'heap', 'global', 'alloc', 'std'
$libraries = $names -join ','
$failed = 0

function Rattle([string[]]$arguments) {
    # Its notes are on standard error, which must not stop this script.
    $ErrorActionPreference = 'Continue'
    $text = & $rattle @arguments 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0) { throw "rattle.exe $($arguments[0]) ended with ${LASTEXITCODE}: $text" }
}
function Compile([string]$name) {
    $below = @($names | ForEach-Object { '--interface', "$std\$_.interface", '--codegen-interface', "$std\$_.codegen-interface" })
    Rattle (@('object', '--target', 'x86_64-windows', '--baseline', '--library-crates', $libraries, '--crate-name', $name, '--output', "$work\$name.object") + $below + "$here\$name.rt")
}
function Link([string]$name, [string[]]$options) {
    Rattle (@('link', '--unproved', '--target', 'x86_64-windows', '--library-crates', $libraries, '--crate-name', $name, '--output', "$work\$name.exe") + $options + "$work\$name.object" + @($names | ForEach-Object { "$std\$_.object" }))
}
# Runs a program with its output in files, and stops it after a minute. Returns the exit code, or 'hangs', and the text.
function Run([string]$program, [string[]]$arguments, [string]$folder) {
    $options = @{ FilePath = $program; WorkingDirectory = $folder; PassThru = $true; NoNewWindow = $true
        RedirectStandardOutput = "$work\out.txt"; RedirectStandardError = "$work\err.txt" }
    if ($arguments) { $options.ArgumentList = $arguments }
    $process = Start-Process @options
    $null = $process.Handle  # Without this, PowerShell 5.1 loses the exit code.
    if ($process.WaitForExit(60000)) { $code = '0x{0:X8}' -f $process.ExitCode } else { $process.Kill(); $process.WaitForExit(); $code = 'hangs' }
    return @{ Code = $code; Text = [IO.File]::ReadAllText("$work\out.txt"); Error = [IO.File]::ReadAllText("$work\err.txt").Trim() }
}

'== files'
try {
    Compile 'watch'; Link 'watch' @()
    New-Item -ItemType Directory "$work\files" | Out-Null
    $r = Run "$work\watch.exe" @() "$work\files"
    $got = @($r.Text -split "`r?`n" | Where-Object { $_ })
    $want = @([IO.File]::ReadAllText($Expected) -split "`r?`n" | Where-Object { $_ })
    for ($i = 0; $i -lt [Math]::Max($got.Count, $want.Count); $i++) {
        if ($got[$i] -ceq $want[$i]) { "same     $($got[$i])" } else { "DIFFERS  $($got[$i])   (Linux: $($want[$i]))" }
    }
    if ($r.Code -ne '0x00000000') { "watch.exe ended with $($r.Code): $($r.Error)"; $failed = 1 }
} catch { "FAILED: $_"; $failed = 1 }

'== console'
try {
    Compile 'console'; Link 'console' @()
    # A process of its own, since a step of CI has no console that can be read.
    $child = Start-Process powershell -PassThru -WindowStyle Hidden -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$here\console.ps1`"", "`"$work`""
    if (-not $child.WaitForExit(60000)) { $child.Kill(); throw 'console.ps1 hangs' }
    if (-not (Test-Path "$work\screen.txt")) { throw 'console.ps1 wrote nothing' }
    $letters = [string][char]0xE4 + [char]0xF6 + [char]0xFC + [char]0x20AC
    $screen = [IO.File]::ReadAllText("$work\screen.txt")
    foreach ($line in 'output', 'copy') {
        if ($screen.Contains("$line $letters")) { "same     the console shows the letters of: $line" } else { "DIFFERS  the console doesn't show the letters of: $line" }
    }
    'the console, with each letter that is not ASCII as its number:'
    ($screen.Trim() -replace "`r", '') -split "`n" | ForEach-Object { '  ' + [regex]::Replace($_, '[^\x20-\x7E]', { param($m) '<{0:X4}>' -f [int][char]$m.Value }) }
    foreach ($line in [IO.File]::ReadAllText("$work\answers.txt").Trim() -split "`n") {
        if ($line -match 'true$') { "same     $line" } else { "DIFFERS  $line   (Linux: true)" }
    }
} catch { "FAILED: $_"; $failed = 1 }

'== the stack of a spawned thread, used up by code of a DLL'
try {
    Push-Location $work
    $ErrorActionPreference = 'Continue'
    $text = rustc --edition 2021 -O --crate-type cdylib --crate-name first_run -o "$work\first_run.dll" "$here\stack.rs" 2>&1 | Out-String
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    Pop-Location
    if ($code -ne 0) { throw "rustc: $text" }
    Compile 'stack'; Link 'stack' @('--image', "$work\first_run.dll")
    $mib = 1048576
    foreach ($size in 0, (16 * $mib)) {
        # The default is as much as the first thread has, which is 8 MiB.
        $has = if ($size -eq 0) { 8 * $mib } else { $size }
        foreach ($kind in 'small', 'large') {
            $frame = if ($kind -eq 'small') { 1024 } else { 262144 }
            # It has room for this, so it has to come back.
            $cases = @(@{ Bytes = $has / 2; Returns = $true })
            foreach ($over in 65536, $mib, (64 * $mib)) { $cases += @{ Bytes = $has + $over; Returns = $false } }
            foreach ($case in $cases) {
                $r = Run "$work\stack.exe" @("$size", $kind, "$($case.Bytes)") $work
                $returned = $r.Text -match 'returned'
                $what = "stack $has, frames of $frame, uses $($case.Bytes): $($r.Code)$(if ($returned) { ', returned' })"
                if ($case.Returns) { $good = $returned -and $r.Code -eq '0x00000000' } else { $good = -not $returned -and $r.Code -notin '0x00000000', 'hangs' }
                if ($good) { "ok       $what" } else { "WRONG    $what $($r.Error)"; $failed = 1 }
            }
        }
    }
} catch { "FAILED: $_"; $failed = 1 }
exit $failed
