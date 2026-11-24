<#
.SYNOPSIS
    Launch the StructAI VTK Interactive Workbench GUI.
.PARAMETER UsmPath
    Optional path to a USM JSON file to load on startup.
.PARAMETER Background
    Initial background color preset (dark, white, light, slate, black, cad_blue) or hex (#rrggbb).
#>
param(
    [Parameter(Position = 0)]
    [string]$UsmPath = "",

    [string]$Background = "dark"
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$PythonExe = Join-Path $RepoRoot "python\.venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    throw "StructAI Python virtual environment not found at: $PythonExe"
}

if ($env:QT_QPA_PLATFORM -eq "offscreen") {
    Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue
}

$GuiArgs = @("-m", "structai.viewer", "--bg", $Background)
if ($UsmPath -ne "") {
    $GuiArgs += $UsmPath
}

& $PythonExe @GuiArgs
exit $LASTEXITCODE
