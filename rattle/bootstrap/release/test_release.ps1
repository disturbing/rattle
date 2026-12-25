# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# test_release.ps1 -Dist DIR -Reference DIR -Work DIR [-Node FILE]: installs the archive for Windows from the folder Dist
# into a new folder, whose name has a space, and uses it as a user would: outside any checkout, and with nothing on the
# PATH but the system and the install. Reference is what wasm_reference.sh wrote with the Linux compiler of the same
# sources: programs, what they print, and the sha256 of their modules. Windows PowerShell 5.1.
param(
    [Parameter(Mandatory)][string]$Dist,
    [Parameter(Mandatory)][string]$Reference,
    [Parameter(Mandatory)][string]$Work,
    [string]$Node = (Get-Command node).Source
)
Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
$dist = (Resolve-Path $Dist).Path
$reference = (Resolve-Path $Reference).Path
$work = (New-Item -ItemType Directory -Path $Work).FullName
$failed = 0
function Pass([string]$what) { "ok: $what" }
function Fail([string]$what) { $script:failed++; "FAILED: $what" }

# Runs a program with nothing on its standard input, in the folder of the test, and keeps its output's bytes.
function Run([string]$program, [string[]]$words, [string]$at = $work) {
    $quoted = foreach ($word in $words) { if ($word -match '\s') { '"' + $word + '"' } else { $word } }
    $options = @{ FilePath = $program; WorkingDirectory = $at; NoNewWindow = $true; PassThru = $true
        RedirectStandardInput = "$work\empty"; RedirectStandardOutput = "$work\stdout"; RedirectStandardError = "$work\stderr" }
    if ($quoted) { $options.ArgumentList = $quoted }
    $watch = [Diagnostics.Stopwatch]::StartNew()
    # Not with -Wait, which looks only once a second whether the program has ended. Reading Handle keeps the exit status.
    $process = Start-Process @options
    $null = $process.Handle
    $process.WaitForExit()
    @{ Code = $process.ExitCode; Time = $watch.ElapsedMilliseconds; Said = [IO.File]::ReadAllText("$work\stderr") }
}
function Same([string]$one, [string]$other) { (Get-FileHash $one).Hash -eq (Get-FileHash $other).Hash }
[IO.File]::WriteAllText("$work\empty", '')

# ---- What is published

$bad = @(foreach ($line in Get-Content "$dist\SHA256SUMS") {
    $sum, $name = $line -split '\s+', 2
    if ((Get-FileHash (Join-Path $dist $name)).Hash -ne $sum) { $name }
})
if ($bad) { Fail "SHA256SUMS is wrong for $bad" } else { Pass 'SHA256SUMS' }

# ---- The installer

$env:RATTLE_HOME = "$work\a home\Rattle"
$env:LOCALAPPDATA = "$work\a home\Local"
New-Item -ItemType Directory $env:LOCALAPPDATA | Out-Null
foreach ($name in 'RATTLE_CACHE', 'XDG_CACHE_HOME') { Remove-Item "Env:$name" -ErrorAction SilentlyContinue }

$archive = (Get-ChildItem "$dist\rattle-*-x86_64-windows.zip").FullName
$damaged = (New-Item -ItemType Directory "$work\damaged").FullName
$bytes = [IO.File]::ReadAllBytes($archive)
$bytes[[int]($bytes.Length / 2)] = $bytes[[int]($bytes.Length / 2)] -bxor 1
[IO.File]::WriteAllBytes((Join-Path $damaged (Split-Path -Leaf $archive)), $bytes)
$env:RATTLE_DOWNLOADS = $damaged
$why = ''
try { Get-Content -Raw "$dist\install.ps1" | Invoke-Expression } catch { $why = "$_" }
if ($why -match 'wrong checksum' -and -not (Get-ChildItem $env:RATTLE_HOME)) { Pass 'refuses a damaged archive, and leaves nothing' }
else { Fail "a damaged archive: '$why', and left $(Get-ChildItem $env:RATTLE_HOME)" }

$env:RATTLE_DOWNLOADS = $dist
$watch = [Diagnostics.Stopwatch]::StartNew()
Get-Content -Raw "$dist\install.ps1" | Invoke-Expression
Pass "installs in $($watch.ElapsedMilliseconds) ms"
Get-Content -Raw "$dist\install.ps1" | Invoke-Expression
$folder = (Get-ChildItem $env:RATTLE_HOME).FullName
if ($folder -is [string]) { Pass 'a second install changes nothing' } else { Fail "a second install left $folder" }

$env:Path = "$folder\bin;$env:SystemRoot\System32;$env:SystemRoot"
$rattle = "$folder\bin\rattle.exe"
$text = [Text.Encoding]::GetEncoding(28591)
foreach ($file in 'rattle.exe', 'rattle_host.dll') {
    $content = $text.GetString([IO.File]::ReadAllBytes("$folder\bin\$file"))
    $found = @('D:\a\', 'runneradmin', '/home/runner', 'actions-runner' | Where-Object { $content.Contains($_) })
    if ($found) { Fail "$file names a folder of the machine that built it: $found" } else { Pass "$file names no folder of its build" }
}

# ---- Programs for Windows

$programs = (New-Item -ItemType Directory "$work\programs").FullName
Copy-Item "$reference\programs\*" $programs
$names = (Get-ChildItem "$programs\*.rt").BaseName
$library = Get-Content "$folder\lib\x86_64-windows\std.crates"
foreach ($level in @(), @('--baseline')) {
    foreach ($name in 'hello', 'library_loans', 'word_frequency') {
        $built = Run $rattle (@('build', '--unproved') + $level + @('--crate-name', $name, '--output', "$name.exe") + $library + "$name=programs/$name.rt,core,std")
        if ($built.Code -ne 0) { Fail "$name.exe $level is not built: $($built.Said)"; continue }
        $ran = Run "$work\$name.exe" @()
        if ($ran.Code -eq 0 -and (Same "$work\stdout" "$programs\$name.stdout")) { Pass "$name.exe $level, built in $($built.Time) ms" }
        else { Fail "$name.exe $level ends with $($ran.Code) or prints something else" }
    }
}

# ---- WebAssembly, with the library's files and with its sources

$sums = @{}
foreach ($line in Get-Content "$reference\wasm.sums") { $sum, $name = $line -split '\s+\*?', 2; $sums[$name] = $sum }
$library = Get-Content "$folder\lib\wasm32\std.crates"
function Test-Module([string]$module, [string]$name, [string[]]$words, [string]$at = $work, [string]$program = "programs/$name.rt") {
    $built = Run $rattle (@('build', '--unproved', '--target', 'wasm32', '--crate-name', $name, '--output', "$work\$module") + $words + "$name=$program,core,std") $at
    if ($built.Code -ne 0) { Fail "$module is not built: $($built.Said)"; return }
    $equal = (Get-FileHash "$work\$module").Hash -eq $sums[$module]
    $ran = Run $Node @("$folder\wasm\run.mjs", "$work\$module")
    $right = $ran.Code -eq 0 -and (Same "$work\stdout" "$programs\$name.stdout")
    $what = "$module, $((Get-Item "$work\$module").Length) bytes in $($built.Time) ms"
    if ($equal -and $right) { Pass "$what, has the bytes that Linux makes and runs in Node" }
    else { Fail "$what. The bytes of Linux: $equal. Right in Node: $right. $($ran.Said)" }
}
foreach ($name in $names) {
    Test-Module "$name.wasm" $name $library
    Test-Module "$name.O3.wasm" $name (@('-O3') + $library)
}

$sources = @('--library-crates', 'core,os,access,global,alloc,heap,std')
foreach ($crate in 'core', 'os,core', 'access,core,os', 'global,core', 'alloc,core,global', 'heap,core,os,access,alloc', 'std,core,os,access,heap,global,alloc') {
    $name = $crate.Split(',')[0]
    $sources += "$name=library/$name/src/lib.rt" + $crate.Substring($name.Length)
}
# A module has the paths of its sources, for its messages, and Linux had these too. So there is a link to the library.
cmd /c mklink /J "$work\library" "$folder\library" | Out-Null
foreach ($time in 'first', 'second') { Test-Module 'hello.sources.wasm' 'hello' $sources }
$kept = @(Get-ChildItem "$env:LOCALAPPDATA\rattle" -Recurse -Filter sums -ErrorAction SilentlyContinue)
if ($kept.Count -eq 1) { Pass "the library's units are kept in $($kept[0].DirectoryName)" } else { Fail "$($kept.Count) kept entries of the library in LOCALAPPDATA" }
# As someone writes paths on Windows. A program has no absolute path in it, so these are the same bytes too.
$whole = $sources -replace '=library/(\w+)/src/lib.rt', "=$folder\library\`$1\src\lib.rt"
Test-Module 'hello.sources.wasm' 'hello' $whole $work "$programs\hello.rt"

# ---- A module whose host calls its functions, which has a library of its own

$modules = Get-Content "$folder\lib\wasm32-library\std.crates"
Copy-Item "$reference\module.rs" "$work\module.rs"
$options = @('--wasm-library', '--wasm-frame', '4096')
foreach ($level in @(), @('-O3')) {
    $name = if ($level) { 'module.O3.wasm' } else { 'module.wasm' }
    $built = Run $rattle (@('build', '--unproved', '--target', 'wasm32') + $options + $level + @('--crate-name', 'module', '--output', $name) + $modules + 'module=module.rs,core,std')
    if ($built.Code -eq 0 -and (Get-FileHash "$work\$name").Hash -eq $sums[$name]) { Pass "$name in $($built.Time) ms has the bytes that Linux makes" }
    else { Fail "$name has other bytes than on Linux, or is not built: $($built.Said)" }
}

# ---- Sessions, which build again after an edit. Each module has to be a fresh build's.

# A `rattle build` that keeps running, whose answers and orders go through pipes.
function Start-Session([string[]]$words) {
    $info = New-Object Diagnostics.ProcessStartInfo $rattle
    $info.Arguments = (@(foreach ($word in $words) { if ($word -match '\s') { '"' + $word + '"' } else { $word } }) -join ' ')
    $info.WorkingDirectory = $work
    $info.UseShellExecute = $false
    $info.RedirectStandardInput = $info.RedirectStandardOutput = $info.RedirectStandardError = $true
    $session = [Diagnostics.Process]::Start($info)
    @{ Process = $session; Errors = $session.StandardError.ReadToEndAsync() }
}
# The next answer, or 'none' after a minute.
function Read-Answer($session) {
    $line = $session.Process.StandardOutput.ReadLineAsync()
    if ($line.Wait(60000)) { $line.Result } else { 'none' }
}
$utf8 = New-Object Text.UTF8Encoding $false
$first = "#[unconfined]`nfn main() {`n    println!(`"one`");`n}`n"
$edits = @(
    @('another text', $first.Replace('one', 'two')),
    @('more code', $first.Replace('println!("one");', 'let it = vec![1u8, 2, 3]; println!("{} {}", it.len(), (it.len() as f64).sqrt());')),
    @('an error', $first.Replace('println!("one");', 'missing();')),
    @('the first text again', $first)
)
$game = "#[unsafe(no_mangle)]`npub extern `"C`" fn step(frame: &mut [u64], control: u64) -> u64 {`n    frame[0] = control * 3;`n    frame.len() as u64`n}`n#[unsafe(no_mangle)]`npub extern `"C`" fn draw(x: f32) -> f32 {`n    x / 2.0`n}`n"
$gameEdits = @(
    @('another number', $game.Replace('* 3', '* 4')),
    @('more code', $game.Replace('x / 2.0', 'let it = vec![x, 2.0]; it.iter().sum::<f32>().sqrt()')),
    @('an error', $game.Replace('x / 2.0', 'missing()')),
    @('the first text again', $game)
)
foreach ($case in @('--incremental', $false), @('--watch', $false), @('--incremental', $true), @('--watch', $true)) {
    $mode, $isLibrary = $case
    $kind, $file, $start, $changes = if ($isLibrary) { 'a library module', 'live.rs', $game, $gameEdits } else { 'wasm32', 'live.rt', $first, $edits }
    [IO.File]::WriteAllText("$work\$file", $start, $utf8)
    $common = @('build', '--unproved', '--target', 'wasm32', '--crate-name', 'live') + $(if ($isLibrary) { $options + $modules } else { $library }) + "live=$file,core,std"
    Remove-Item "$work\live.wasm" -ErrorAction SilentlyContinue
    $session = Start-Session ($common + @($mode, '--output', 'live.wasm'))
    try {
        $answer = Read-Answer $session
        if ($answer -ne 'ok') { Fail "$mode for $kind starts with '$answer'"; continue }
        foreach ($edit in $changes) {
            # In one step, so that a session which watches never sees half a file. PowerShell would pass $null as an empty path.
            [IO.File]::WriteAllText("$work\live.new", $edit[1], $utf8)
            [IO.File]::Replace("$work\live.new", "$work\$file", [NullString]::Value)
            $watch = [Diagnostics.Stopwatch]::StartNew()
            if ($mode -eq '--incremental') { $session.Process.StandardInput.Write("`n"); $session.Process.StandardInput.Flush() }
            $answer = Read-Answer $session
            $time = $watch.ElapsedMilliseconds
            $fresh = Run $rattle ($common + @('--output', 'fresh.wasm'))
            $right = if ($fresh.Code -ne 0) { $answer -eq 'failed' -and -not (Test-Path "$work\live.wasm") }
                else { $answer -eq 'ok' -and (Same "$work\live.wasm" "$work\fresh.wasm") }
            $what = "$mode for $kind, $($edit[0]): '$answer' in $time ms, and a fresh build in $($fresh.Time) ms"
            if ($right) { Pass $what } else { Fail $what }
        }
        if ($mode -eq '--incremental') {
            $session.Process.StandardInput.Close()
            if ($session.Process.WaitForExit(20000) -and $session.Errors.Result -match 'missing') { Pass "$mode for $kind ends with its input, and has named the error" }
            else { Fail "$mode for $kind doesn't end with its input, or didn't name the error" }
        }
    } finally {
        if (-not $session.Process.HasExited) { $session.Process.Kill(); $session.Process.WaitForExit() }
    }
}

# ---- A session that a host drives, with the library's files. They are ready, so it compiles no library.

New-Item -ItemType Directory "$work\serve\app" | Out-Null
$session = Start-Session (@('build', '--serve', '--unproved', '--target', 'wasm32', '--cache', "$work\serve\cache") + $modules)
try {
    $hello = Read-Answer $session | ConvertFrom-Json
    if ($hello.ready -and $hello.protocol -eq 1) { Pass "--serve starts, $($hello.compiler)" } else { Fail '--serve does not start' }
    $id = 0
    foreach ($edit in ,@('the first build', $game) + $gameEdits) {
        [IO.File]::WriteAllText("$work\serve\app\lib.rs", $edit[1], $utf8)
        $request = @{ id = ++$id; do = 'build'; sources = "$work\serve"; output = "$work\serve\live.wasm"; level = 'dev'; kind = 'library'
            main = 'live'; module = @{ frame = 4096; canonical_nans = $false }; crates = @(@{ name = 'live'; root = 'app/lib.rs'; uses = @() }) }
        $watch = [Diagnostics.Stopwatch]::StartNew()
        $session.Process.StandardInput.Write((ConvertTo-Json -Compress -Depth 5 $request) + "`r`n")
        $session.Process.StandardInput.Flush()
        $line = Read-Answer $session
        $time = $watch.ElapsedMilliseconds
        $answer = $line | ConvertFrom-Json
        $fresh = Run $rattle (@('build', '--unproved', '--target', 'wasm32') + $options + @('--crate-name', 'live', '--output', "$work\fresh.wasm") + $modules + 'live=app/lib.rs,core,std') "$work\serve"
        $right = $answer.id -eq $id -and $(if ($fresh.Code -ne 0) { $answer.result -eq 'failed' -and $answer.errors[0].file -eq 'app/lib.rs' -and $answer.errors[0].line -eq 8 }
            else { $answer.result -eq 'ok' -and (Same "$work\serve\live.wasm" "$work\fresh.wasm") })
        if ($right) { Pass "--serve, $($edit[0]): '$($answer.result)' in $time ms" } else { Fail "--serve, $($edit[0]): $line $($fresh.Said)" }
    }
    $session.Process.StandardInput.Close()
    if ($session.Process.WaitForExit(20000) -and $session.Process.ExitCode -eq 0) { Pass '--serve ends with its input' } else { Fail '--serve does not end with its input' }
    if ($session.Errors.Result -match 'compiling the standard library' -or (Get-ChildItem "$work\serve\cache" -ErrorAction SilentlyContinue)) { Fail "--serve compiles a library that is ready: $($session.Errors.Result)" }
    else { Pass "--serve uses the library's files as they are" }
} finally {
    if (-not $session.Process.HasExited) { $session.Process.Kill(); $session.Process.WaitForExit() }
}

# ---- What it refuses

foreach ($case in @(@('-O3'), 'takes no .-O3'), @(@('--incremental'), 'takes neither')) {
    $built = Run $rattle (@('build', '--unproved') + $case[0] + @('--crate-name', 'hello', '--output', 'no.exe') + (Get-Content "$folder\lib\x86_64-windows\std.crates") + 'hello=programs/hello.rt,core,std')
    if ($built.Code -ne 0 -and $built.Said -match $case[1] -and -not (Test-Path "$work\no.exe")) { Pass "refuses $($case[0]) for Windows" }
    else { Fail "$($case[0]) for Windows: $($built.Code), $($built.Said)" }
}

"$failed failed"
exit [Math]::Min($failed, 1)
