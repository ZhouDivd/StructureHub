# StructAI Hub — one-shot acceptance gate
#
# Runs every automated check that backs docs/ACCEPTANCE_REPORT.md:
#   ruff  ->  pytest (offscreen Qt)  ->  known-answer benchmarks + independent
#   equilibrium audit  ->  MCP tool inventory  ->  dotnet build/test
#
# Usage:
#   pwsh scripts/run-acceptance.ps1                 # full gate (needs ETABS-free step only)
#   pwsh scripts/run-acceptance.ps1 -SkipDotnet     # python-only gate
#   pwsh scripts/run-acceptance.ps1 -SkipBenchmarks
#
# Exit code: 0 = all checks passed, 1 = at least one check failed.

[CmdletBinding()]
param(
    [switch]$SkipDotnet,
    [switch]$SkipPytest,
    [switch]$SkipBenchmarks,
    [int]$ExpectMcpTools = 12
)

$ErrorActionPreference = 'Stop'
$script:repoRoot = Split-Path -Parent $PSScriptRoot
$script:venvBin = Join-Path $script:repoRoot 'python\.venv\Scripts'
$script:passed = @()
$script:failed = @()

function Get-Executable {
    param([string]$Name, [string[]]$FallbackPaths)
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue
    if ($null -ne $cmd) { return $cmd.Source }
    foreach ($candidate in $FallbackPaths) {
        if (Test-Path -LiteralPath $candidate) { return $candidate }
    }
    return $null
}

function Invoke-NativeCheck {
    param(
        [string]$Name,
        [string]$Exe,
        [string[]]$Arguments
    )
    Write-Host "`n=== $Name ===" -ForegroundColor Cyan
    $output = & $Exe @Arguments 2>&1
    $code = $LASTEXITCODE
    if ($code -eq 0) {
        $script:passed += $Name
        Write-Host "PASS  $Name" -ForegroundColor Green
        return $output
    }
    $script:failed += "$Name (exit=$code)"
    Write-Host "FAIL  $Name (exit=$code)" -ForegroundColor Red
    $output | Select-Object -Last 25 | ForEach-Object { Write-Host "      $_" -ForegroundColor DarkGray }
    return $output
}

# ----------------------------------------------------------------------
# Preconditions
# ----------------------------------------------------------------------
if (-not (Test-Path -LiteralPath $script:venvBin)) {
    Write-Host "Missing virtualenv: $script:venvBin" -ForegroundColor Red
    exit 1
}
$python = Join-Path $script:venvBin 'python.exe'
$pytest = Join-Path $script:venvBin 'pytest.exe'
$ruff = Join-Path $script:venvBin 'ruff.exe'
$mcp = Join-Path $script:venvBin 'structai-mcp.exe'
$env:QT_QPA_PLATFORM = 'offscreen'

Push-Location $script:repoRoot
try {
    # ------------------------------------------------------------------
    # 1. Lint
    # ------------------------------------------------------------------
    Invoke-NativeCheck -Name 'ruff check' -Exe $ruff -Arguments @('check', 'python\src', 'python\tests') | Out-Null

    # ------------------------------------------------------------------
    # 2. Python unit tests
    # ------------------------------------------------------------------
    if (-not $SkipPytest) {
        Invoke-NativeCheck -Name 'pytest' -Exe $pytest -Arguments @('python\tests', '-q') | Out-Null
    }

    # ------------------------------------------------------------------
    # 3. Known-answer benchmarks + independent equilibrium audit (offline)
    #    Gate: patterns with self-weight factor 0 must match the solver
    #    reaction within 0.5%; self-weight cases are reported as REVIEW.
    # ------------------------------------------------------------------
    if (-not $SkipBenchmarks) {
        Invoke-NativeCheck -Name 'benchmarks (offline + gate)' -Exe $python -Arguments @(
            '-m', 'structai.benchmarks', '--offline', '--gate', '--output', 'output\benchmarks'
        ) | Out-Null
    }

    # ------------------------------------------------------------------
    # 4. MCP tool inventory
    # ------------------------------------------------------------------
    Write-Host "`n=== MCP tool inventory ===" -ForegroundColor Cyan
    $raw = & $mcp --list-tools 2>&1
    $code = $LASTEXITCODE
    $toolCount = -1
    try { $toolCount = ($raw | ConvertFrom-Json).Count } catch { $toolCount = -1 }
    if ($code -eq 0 -and $toolCount -eq $ExpectMcpTools) {
        $script:passed += 'MCP tools'
        Write-Host "PASS  MCP tools = $toolCount" -ForegroundColor Green
    }
    else {
        $script:failed += "MCP tools (exit=$code, parsed=$toolCount, expected=$ExpectMcpTools)"
        Write-Host "FAIL  MCP tools (exit=$code, parsed=$toolCount, expected=$ExpectMcpTools)" -ForegroundColor Red
    }

    # ------------------------------------------------------------------
    # 5. .NET build + tests
    # ------------------------------------------------------------------
    if (-not $SkipDotnet) {
        $dotnet = Get-Executable -Name 'dotnet' -FallbackPaths @('C:\Program Files\dotnet\dotnet.exe')
        if ($null -eq $dotnet) {
            $script:failed += 'dotnet (not found)'
            Write-Host "FAIL  dotnet not found on PATH or C:\Program Files\dotnet" -ForegroundColor Red
        }
        else {
            $solution = Get-ChildItem -LiteralPath $script:repoRoot -Filter '*.sln' -File | Select-Object -First 1
            if ($null -eq $solution) {
                $script:failed += 'dotnet (no .sln found)'
                Write-Host "FAIL  no .sln found in repo root" -ForegroundColor Red
            }
            else {
                Invoke-NativeCheck -Name 'dotnet build' -Exe $dotnet -Arguments @(
                    'build', $solution.FullName, '-c', 'Release', '-v', 'minimal'
                ) | Out-Null
                Invoke-NativeCheck -Name 'dotnet test' -Exe $dotnet -Arguments @(
                    'test', $solution.FullName, '-c', 'Release', '--no-build', '-v', 'quiet'
                ) | Out-Null
            }
        }
    }
}
finally {
    Pop-Location
}

# ----------------------------------------------------------------------
# Summary
# ----------------------------------------------------------------------
Write-Host "`n================ SUMMARY ================" -ForegroundColor Cyan
foreach ($name in $script:passed) { Write-Host "  PASS  $name" -ForegroundColor Green }
foreach ($name in $script:failed) { Write-Host "  FAIL  $name" -ForegroundColor Red }
Write-Host "=========================================" -ForegroundColor Cyan

if ($script:failed.Count -gt 0) {
    Write-Host "Acceptance gate: FAILED" -ForegroundColor Red
    exit 1
}
Write-Host "Acceptance gate: PASSED" -ForegroundColor Green
exit 0
