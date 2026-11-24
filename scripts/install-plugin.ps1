[CmdletBinding()]
param(
    [string]$TargetDir = (Join-Path $env:USERPROFILE ".gemini\config\plugins\structai-hub")
)

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$SourceDir = Join-Path $RepoRoot "plugin\structai-hub"

if (-not (Test-Path -LiteralPath $SourceDir -PathType Container)) {
    throw "Plugin source directory not found: '$SourceDir'."
}

$RequiredFiles = @(
    "plugin.json",
    "mcp_config.json",
    "rules\AGENTS.md",
    "skills\structai-workflow\SKILL.md",
    "assets\logo.svg",
    "README.md"
)

foreach ($RelPath in $RequiredFiles) {
    $SrcPath = Join-Path $SourceDir $RelPath
    if (-not (Test-Path -LiteralPath $SrcPath -PathType Leaf)) {
        throw "Required plugin file missing: '$SrcPath'."
    }
}

$VenvPython = Join-Path $RepoRoot "python\.venv\Scripts\python.exe"
if (Test-Path -LiteralPath $VenvPython -PathType Leaf) {
    $ResolvedPython = (Resolve-Path -LiteralPath $VenvPython).Path
} else {
    Write-Warning "Virtual environment Python not found at '$VenvPython'. Falling back to 'python' in mcp_config.json."
    $ResolvedPython = "python"
}

if (Test-Path -LiteralPath $TargetDir) {
    Remove-Item -LiteralPath $TargetDir -Recurse -Force
}
New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null

Write-Host "Installing StructAI Hub plugin from '$SourceDir' to '$TargetDir'..."
Copy-Item -Path (Join-Path $SourceDir "*") -Destination $TargetDir -Recurse -Force

# Update mcp_config.json in the installed target directory with the resolved Python executable
$InstalledMcpPath = Join-Path $TargetDir "mcp_config.json"
$McpConfig = Get-Content -LiteralPath $InstalledMcpPath -Raw -Encoding UTF8 | ConvertFrom-Json
$McpConfig.mcpServers."structai-hub".command = $ResolvedPython
$JsonOutput = ($McpConfig | ConvertTo-Json -Depth 10) + [Environment]::NewLine
[System.IO.File]::WriteAllText($InstalledMcpPath, $JsonOutput, [System.Text.UTF8Encoding]::new($false))

# Clear any Zone.Identifier alternate data streams on copied files
Get-ChildItem -LiteralPath $TargetDir -Recurse -File | ForEach-Object {
    try {
        Unblock-File -LiteralPath $_.FullName -ErrorAction SilentlyContinue
    } catch {
        # Ignore platforms or filesystems without ADS support
    }
    try {
        Remove-Item -LiteralPath $_.FullName -Stream "Zone.Identifier" -ErrorAction SilentlyContinue
    } catch {
        # Ignore if no Zone.Identifier stream exists
    }
}

Write-Host "Installed files:"
Get-ChildItem -LiteralPath $TargetDir -Recurse -File | Sort-Object FullName | ForEach-Object {
    Write-Host ("  {0} ({1} bytes)" -f $_.FullName, $_.Length)
}
Write-Host ""
Write-Host "Plugin installed without modifying config.json."
Write-Host "Enable or manage it in Antigravity Customizations: [StructAI Hub](customization://structai-hub)"
