[CmdletBinding()]
param(
    [string]$Configuration = "Release",
    [string]$TargetDir = (Join-Path $env:APPDATA "Grasshopper\Libraries\StructAI")
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$SourceDir = Join-Path $RepoRoot "dotnet\StructAI.Grasshopper\bin\$Configuration\net10.0-windows"

if (-not (Test-Path -LiteralPath $SourceDir -PathType Container)) {
    throw "StructAI.Grasshopper build output directory not found: '$SourceDir'. Build dotnet\StructAI.Grasshopper (-c $Configuration) first."
}

$RequiredFiles = @(
    "StructAI.Grasshopper.gha",
    "StructAI.Core.dll",
    "StructAI.Rhino.dll"
)

foreach ($FileName in $RequiredFiles) {
    $SrcPath = Join-Path $SourceDir $FileName
    if (-not (Test-Path -LiteralPath $SrcPath -PathType Leaf)) {
        throw "Required plugin file '$FileName' not found in '$SourceDir'. Build dotnet\StructAI.Grasshopper (-c $Configuration) first."
    }
}

if (-not (Test-Path -LiteralPath $TargetDir -PathType Container)) {
    New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
}

$FilesToCopy = [System.Collections.Generic.List[string]]::new()
foreach ($FileName in $RequiredFiles) {
    $FilesToCopy.Add($FileName)
}
foreach ($PdbFile in (Get-ChildItem -LiteralPath $SourceDir -Filter "*.pdb" -File | Sort-Object Name)) {
    $FilesToCopy.Add($PdbFile.Name)
}

Write-Host "Installing StructAI Grasshopper plugin from '$SourceDir' to '$TargetDir'..."
foreach ($FileName in $FilesToCopy) {
    $SrcPath = Join-Path $SourceDir $FileName
    $DstPath = Join-Path $TargetDir $FileName
    Copy-Item -LiteralPath $SrcPath -Destination $DstPath -Force
    $Installed = Get-Item -LiteralPath $DstPath
    Write-Host ("  {0} ({1} bytes)" -f $Installed.FullName, $Installed.Length)
}
