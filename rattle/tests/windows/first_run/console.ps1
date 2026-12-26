# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0

# console.ps1 WORK, started by first_run.ps1 in a console of its own: runs console.exe with no redirection, and writes what the console
# shows then into WORK\screen.txt.
param([string]$Work)
try {
    Clear-Host
    & "$Work\console.exe" "$Work\answers.txt"
    $raw = $Host.UI.RawUI
    $area = New-Object Management.Automation.Host.Rectangle 0, 0, ($raw.BufferSize.Width - 1), 20
    $cells = $raw.GetBufferContents($area)
    $lines = for ($y = 0; $y -lt $cells.GetLength(0); $y++) {
        (-join (0..($cells.GetLength(1) - 1) | ForEach-Object { $cells[$y, $_].Character })).TrimEnd()
    }
    [IO.File]::WriteAllText("$Work\screen.txt", ($lines -join "`n"))
} catch {
    [IO.File]::WriteAllText("$Work\screen.txt", "console.ps1 failed: $_")
}
