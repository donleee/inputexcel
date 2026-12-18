param(
    [switch]$SkipPreflight,
    [switch]$BaselineOnly
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$projectRoot = Split-Path -Parent $PSScriptRoot

function Write-Step {
    param([Parameter(Mandatory)] [string]$Name)
    Write-Host "=== $Name ==="
}

function Invoke-ExternalStep {
    param(
        [Parameter(Mandatory)] [string]$Name,
        [Parameter(Mandatory)] [string]$Command,
        [string[]]$ArgumentList = @()
    )

    Write-Step -Name $Name
    & $Command @ArgumentList
    $exitCode = $LASTEXITCODE

    if ($exitCode -ne 0) {
        throw "$Name failed with exit code $exitCode"
    }
}

Write-Step -Name 'Harness Structure'
$requiredFiles = @(
    'AGENTS.md',
    'PRODUCT.md',
    'ARCHITECTURE.md',
    'TASKS.md',
    'README.md',
    '.env.example',
    'docs\HARNESS.md',
    'scripts\agent-preflight.ps1',
    'scripts\verify.ps1'
)

foreach ($relativePath in $requiredFiles) {
    $fullPath = Join-Path -Path $projectRoot -ChildPath $relativePath
    if (-not (Test-Path -LiteralPath $fullPath -PathType Leaf)) {
        throw "Required baseline file is missing: $relativePath"
    }
    Write-Host "[PASS] $relativePath"
}

Write-Step -Name 'PowerShell Syntax'
$powershellFiles = Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.ps1' -File

foreach ($file in $powershellFiles) {
    $tokens = $null
    $parseErrors = $null
    [void][System.Management.Automation.Language.Parser]::ParseFile(
        $file.FullName,
        [ref]$tokens,
        [ref]$parseErrors
    )

    if ($parseErrors.Count -gt 0) {
        $messages = $parseErrors.Message -join '; '
        throw "PowerShell syntax failed for $($file.Name): $messages"
    }

    Write-Host "[PASS] $($file.Name)"
}

if (-not $SkipPreflight) {
    Invoke-ExternalStep -Name 'Agent Preflight' -Command (Join-Path -Path $PSScriptRoot -ChildPath 'agent-preflight.ps1')
}

if ($BaselineOnly) {
    Write-Host '[SKIP] Project checks: BaselineOnly was requested.'
    Write-Host '=== Verification Passed (baseline only) ==='
    exit 0
}

$packageJsonPath = Join-Path -Path $projectRoot -ChildPath 'package.json'

if (-not (Test-Path -LiteralPath $packageJsonPath -PathType Leaf)) {
    $pythonCandidates = @()
    $venvPython = Join-Path -Path $projectRoot -ChildPath '.venv\Scripts\python.exe'
    if (Test-Path -LiteralPath $venvPython -PathType Leaf) {
        $pythonCandidates += $venvPython
    }
    $pythonCommand = Get-Command python -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($pythonCommand) {
        $pythonCandidates += $pythonCommand.Source
    }

    if ($pythonCandidates.Count -eq 0) {
        throw 'No package.json or Python interpreter found for project verification.'
    }

    $python = $pythonCandidates[0]
    Write-Host "[INFO] Python project detected: $python"

    Invoke-ExternalStep -Name 'Python Compile' -Command $python -ArgumentList @(
        '-m', 'compileall', '-q',
        'modules', 'pages', 'scripts',
        'app.py', 'config.py', 'storage.py', 'pipeline.py', 'ui_helpers.py'
    )
    Invoke-ExternalStep -Name 'Python Tests' -Command $python -ArgumentList @(
        '-m', 'pytest', '-q'
    )

    Write-Host '=== Verification Passed ==='
    exit 0
}

Write-Step -Name 'Package Scripts'
$packageJson = Get-Content -LiteralPath $packageJsonPath -Raw | ConvertFrom-Json
$availableScripts = if ($packageJson.scripts) {
    @($packageJson.scripts.PSObject.Properties.Name)
}
else {
    @()
}

if (Test-Path -LiteralPath (Join-Path $projectRoot 'pnpm-lock.yaml')) {
    $packageManager = 'pnpm'
}
elseif (Test-Path -LiteralPath (Join-Path $projectRoot 'yarn.lock')) {
    $packageManager = 'yarn'
}
elseif (
    (Test-Path -LiteralPath (Join-Path $projectRoot 'bun.lock')) -or
    (Test-Path -LiteralPath (Join-Path $projectRoot 'bun.lockb'))
) {
    $packageManager = 'bun'
}
else {
    $packageManager = 'npm'
}

$packageManagerCommand = Get-Command $packageManager -ErrorAction SilentlyContinue
if (-not $packageManagerCommand) {
    throw "Detected package manager '$packageManager', but it is not available on PATH."
}

$checks = @('check:encoding', 'lint', 'typecheck', 'test', 'build')
$executedCheckCount = 0

Push-Location -LiteralPath $projectRoot
try {
    foreach ($check in $checks) {
        if ($availableScripts -notcontains $check) {
            Write-Host "[SKIP] ${check}: script is not defined in package.json."
            continue
        }

        $executedCheckCount++
        Invoke-ExternalStep -Name $check -Command $packageManagerCommand.Source -ArgumentList @('run', $check)
    }
}
finally {
    Pop-Location
}

if ($executedCheckCount -eq 0) {
    Write-Host '[SKIP] No standard project verification scripts are defined.'
}

Write-Host '=== Verification Passed ==='
exit 0
