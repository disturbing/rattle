# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# Installs a prebuilt, native Rattle compiler with its standard library on 64-bit Windows, for this user alone.
#
#   irm https://github.com/disturbing/rattle/releases/download/toolchain-VERSION/install.ps1 | iex
#
# RATTLE_HOME       the folder to install into (default: %LOCALAPPDATA%\Programs\Rattle)
# RATTLE_DOWNLOADS  another place to download from: an address, or a folder that has the archive
#
# It needs Windows PowerShell 5.1 or later, and no administrator. It changes no setting: it prints how to put the
# compiler on the PATH. bootstrap/release/package.py fills in the version and the checksums below.
# The compiler and this build of it have no proof, and it was tested on Windows Server 2025 alone.

& {
    Set-StrictMode -Version 2
    $ErrorActionPreference = 'Stop'
    # Windows PowerShell draws a bar that makes a download many times slower.
    $ProgressPreference = 'SilentlyContinue'

    $version = '@VERSION@'
    $checksums = @{
@CHECKSUMS@
    }
    $released = '@SYSTEMS@'

    # `throw` and not `exit`, which would close the window of someone who pasted the line above.
    function Stop-Install([string]$why) { throw "rattle: $why" }

    $system = 'x86_64-windows'
    $processor = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
    if ($env:OS -ne 'Windows_NT') { Stop-Install 'this script is for Windows; the others have install.sh' }
    if ($processor -ne 'AMD64') { Stop-Install "there is no Rattle for a processor of type $processor on Windows" }
    if (-not $checksums.ContainsKey($system)) { Stop-Install "there is no Rattle $version for $system. It is released for: $released" }

    $home_ = if ($env:RATTLE_HOME) { $env:RATTLE_HOME } else { Join-Path $env:LOCALAPPDATA 'Programs\Rattle' }
    if (-not [IO.Path]::IsPathRooted($home_)) { Stop-Install 'RATTLE_HOME has to be a whole path, such as C:\rattle' }
    $home_ = [IO.Path]::GetFullPath($home_)
    $name = "rattle-$version-$system"
    $folder = Join-Path $home_ $name
    $archive = "$name.zip"
    $downloads = if ($env:RATTLE_DOWNLOADS) { $env:RATTLE_DOWNLOADS.TrimEnd('/', '\') } else { "https://github.com/disturbing/rattle/releases/download/toolchain-$version" }

    # One word a line, since a user's folder may have a space in its name. A crate comes after its dependencies.
    function Write-Words([string]$at) {
        $utf8 = New-Object Text.UTF8Encoding $false
        $final = $folder.Replace('\', '/')
        $crates = 'core', 'os', 'access', 'global', 'alloc', 'heap', 'std'
        foreach ($target in Get-ChildItem -LiteralPath (Join-Path $at 'lib') -Directory) {
            $words = @('--library-crates', ($crates -join ','))
            foreach ($crate in $crates) { $words += "$crate=$final/lib/$($target.Name)/$crate.rti" }
            [IO.File]::WriteAllText((Join-Path $target.FullName 'std.crates'), ($words -join "`n") + "`n", $utf8)
        }
        # A module of WebAssembly is made from the files of the library for Linux.
        New-Item -ItemType Directory -Path (Join-Path $at 'lib\wasm32') | Out-Null
        Copy-Item -LiteralPath (Join-Path $at 'lib\x86_64-linux\std.crates') -Destination (Join-Path $at 'lib\wasm32\std.crates')

        $words = @('--logic-hashes', "$final/logic.hashes")
        foreach ($line in [IO.File]::ReadAllLines((Join-Path $at 'logic.hashes'))) {
            $library = $line.Split(' ')[0]
            $words += '--logic', "$library=$final/logic/$library"
        }
        [IO.File]::WriteAllText((Join-Path $at 'logic.words'), ($words -join "`n") + "`n", $utf8)
    }

    if (Test-Path -LiteralPath (Join-Path $folder 'installed')) {
        Write-Host "Rattle $version is already in $folder"
    } elseif (Test-Path -LiteralPath $folder) {
        Stop-Install "$folder exists but isn't a finished install. Move it away and try again"
    } else {
        $new = Join-Path $home_ ('new.' + [IO.Path]::GetRandomFileName())
        New-Item -ItemType Directory -Force -Path $new | Out-Null
        try {
            $file = Join-Path $new $archive
            Write-Host "Downloading $archive"
            if (Test-Path -LiteralPath $downloads -PathType Container) {
                Copy-Item -LiteralPath (Join-Path $downloads $archive) -Destination $file
            } else {
                [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
                Invoke-WebRequest -UseBasicParsing -Uri "$downloads/$archive" -OutFile $file
            }
            if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $checksums[$system]) {
                Stop-Install "$archive has the wrong checksum, so nothing was installed"
            }
            Add-Type -AssemblyName System.IO.Compression.FileSystem
            [IO.Compression.ZipFile]::ExtractToDirectory($file, $new)

            # rattle.exe looks at the processor before anything else, and says which features it lacks, such as AVX2.
            $program = Join-Path $new "$name\bin\rattle.exe"
            $ErrorActionPreference = 'Continue'
            $said = & $program --help 2>&1 | Out-String
            $status = $LASTEXITCODE
            $ErrorActionPreference = 'Stop'
            if ($status -ne 0) { Stop-Install "the compiler doesn't start here (exit status $status), so nothing was installed. $($said.Trim())" }

            Write-Words (Join-Path $new $name)
            [IO.File]::WriteAllText((Join-Path $new "$name\installed"), '')
            Move-Item -LiteralPath (Join-Path $new $name) -Destination $folder
        } finally {
            Remove-Item -LiteralPath $new -Recurse -Force -ErrorAction SilentlyContinue
        }
    }

    $bin = Join-Path $folder 'bin'
    Write-Host ''
    Write-Host "Rattle $version is ready: $(Join-Path $bin 'rattle.exe')"
    if (($env:Path -split ';') -notcontains $bin) {
        Write-Host 'To use it in this window:'
        Write-Host "  `$env:Path = '$bin;' + `$env:Path"
        Write-Host "To use it in each new one, add that folder to your account's Path in the system's settings."
    }
    Write-Host 'To build hello.rt with the standard library, for this machine or as WebAssembly:'
    Write-Host "  rattle build --unproved --crate-name hello --output hello.exe (Get-Content '$folder\lib\x86_64-windows\std.crates') hello=hello.rt,core,std"
    Write-Host "  rattle build --unproved --target wasm32 --crate-name hello --output hello.wasm (Get-Content '$folder\lib\wasm32\std.crates') hello=hello.rt,core,std"
    Write-Host 'This compiler has no proof. On Windows it takes neither -O3 nor --incremental for a Windows program.'
}
