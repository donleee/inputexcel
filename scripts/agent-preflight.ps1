Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$results = [System.Collections.Generic.List[object]]::new()

function Add-PreflightResult {
    param(
        [Parameter(Mandatory)] [string]$Name,
        [Parameter(Mandatory)] [bool]$Passed,
        [Parameter(Mandatory)] [string]$Detail
    )

    $script:results.Add([pscustomobject]@{
        Name = $Name
        Passed = $Passed
        Detail = $Detail
    })
}

function Invoke-CapturedProcess {
    param(
        [Parameter(Mandatory)] [string]$FilePath,
        [string[]]$ArgumentList = @()
    )

    $startInfo = [System.Diagnostics.ProcessStartInfo]::new()
    $startInfo.FileName = $FilePath
    $startInfo.UseShellExecute = $false
    $startInfo.CreateNoWindow = $true
    $startInfo.RedirectStandardOutput = $true
    $startInfo.RedirectStandardError = $true

    if ([System.Runtime.InteropServices.RuntimeInformation]::IsOSPlatform([System.Runtime.InteropServices.OSPlatform]::Windows)) {
        $oemCodePage = [System.Globalization.CultureInfo]::CurrentCulture.TextInfo.OEMCodePage
        $oemEncoding = [System.Text.Encoding]::GetEncoding($oemCodePage)
        $startInfo.StandardOutputEncoding = $oemEncoding
        $startInfo.StandardErrorEncoding = $oemEncoding
    }

    foreach ($argument in $ArgumentList) {
        [void]$startInfo.ArgumentList.Add($argument)
    }

    $process = [System.Diagnostics.Process]::new()
    $process.StartInfo = $startInfo

    try {
        if (-not $process.Start()) {
            throw "Failed to start external process: $FilePath"
        }

        $stdoutTask = $process.StandardOutput.ReadToEndAsync()
        $stderrTask = $process.StandardError.ReadToEndAsync()
        $process.WaitForExit()

        return [pscustomobject]@{
            ExitCode = $process.ExitCode
            Stdout = $stdoutTask.GetAwaiter().GetResult()
            Stderr = $stderrTask.GetAwaiter().GetResult()
        }
    }
    finally {
        $process.Dispose()
    }
}

function Assert-ExternalSuccess {
    param(
        [Parameter(Mandatory)] [string]$Name,
        [Parameter(Mandatory)] [object]$Result
    )

    if ($Result.ExitCode -ne 0) {
        $stderr = if ([string]::IsNullOrWhiteSpace($Result.Stderr)) { '<empty>' } else { $Result.Stderr.Trim() }
        throw "$Name failed with exit code $($Result.ExitCode). stderr: $stderr"
    }
}

$runningOnWindows = [System.Runtime.InteropServices.RuntimeInformation]::IsOSPlatform(
    [System.Runtime.InteropServices.OSPlatform]::Windows
)
$isWsl = $false

if ($env:WSL_DISTRO_NAME) {
    $isWsl = $true
}
elseif (Test-Path -LiteralPath '/proc/version') {
    $procVersion = Get-Content -LiteralPath '/proc/version' -Raw -ErrorAction SilentlyContinue
    $isWsl = $procVersion -match 'Microsoft|WSL'
}

$environmentName = if ($isWsl) {
    'WSL'
}
elseif ($runningOnWindows) {
    'Windows Native'
}
else {
    'Linux/macOS'
}

$osDescription = [System.Runtime.InteropServices.RuntimeInformation]::OSDescription
Add-PreflightResult -Name 'Environment' -Passed $true -Detail "$environmentName :: $osDescription"

$powerShellDetail = "$($PSVersionTable.PSEdition) $($PSVersionTable.PSVersion)"
Add-PreflightResult -Name 'PowerShell' -Passed ($null -ne $PSVersionTable.PSVersion) -Detail $powerShellDetail

$tempBase = [System.IO.Path]::GetFullPath([System.IO.Path]::GetTempPath())
$probeRoot = Join-Path -Path $tempBase -ChildPath 'agent harness [literal path] probe'
$resolvedProbeRoot = [System.IO.Path]::GetFullPath($probeRoot)

if (-not $resolvedProbeRoot.StartsWith($tempBase, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "Unsafe preflight probe path: $resolvedProbeRoot"
}

$probeFile = Join-Path -Path $resolvedProbeRoot -ChildPath 'file with spaces [1].txt'

try {
    [void](New-Item -ItemType Directory -Force -Path $resolvedProbeRoot)
    Set-Content -LiteralPath $probeFile -Value 'literal-path-ok' -NoNewline
    $literalPathValue = Get-Content -LiteralPath $probeFile -Raw
    $literalPathPassed = $literalPathValue -eq 'literal-path-ok'
    Add-PreflightResult -Name 'LiteralPath' -Passed $literalPathPassed -Detail "Read: $probeFile"
}
finally {
    if (Test-Path -LiteralPath $resolvedProbeRoot) {
        Remove-Item -LiteralPath $resolvedProbeRoot -Recurse -Force
    }
}

$environmentVariableName = @('CODEX_HOME', 'TEMP', 'TMP', 'PATH') |
    Where-Object { -not [string]::IsNullOrWhiteSpace([System.Environment]::GetEnvironmentVariable($_)) } |
    Select-Object -First 1

if (-not $environmentVariableName) {
    throw 'Could not read any expected environment variable.'
}

$environmentVariableValue = [System.Environment]::GetEnvironmentVariable($environmentVariableName)
Add-PreflightResult -Name 'EnvironmentVariable' -Passed (-not [string]::IsNullOrWhiteSpace($environmentVariableValue)) -Detail "Read $environmentVariableName"

if ($runningOnWindows) {
    $failureProbeProgram = Join-Path -Path $env:SystemRoot -ChildPath 'System32\where.exe'
    $failureProbeArguments = @('__agent_harness_expected_missing_command__')
}
else {
    $failureProbeProgram = (Get-Command sh -ErrorAction Stop).Source
    $failureProbeArguments = @('-c', 'printf "expected probe failure\n" >&2; exit 7')
}

$failureProbe = Invoke-CapturedProcess -FilePath $failureProbeProgram -ArgumentList $failureProbeArguments
$failureWasRaised = $false
$failureMessage = ''

try {
    Assert-ExternalSuccess -Name 'Expected failure probe' -Result $failureProbe
}
catch {
    $failureWasRaised = $true
    $failureMessage = $_.Exception.Message
}

$stderrWasReported = $failureMessage -match 'stderr:' -and -not [string]::IsNullOrWhiteSpace($failureProbe.Stderr)
Add-PreflightResult -Name 'NonzeroExitStops' -Passed $failureWasRaised -Detail "Observed exit code $($failureProbe.ExitCode) without retry"
Add-PreflightResult -Name 'StderrCapture' -Passed $stderrWasReported -Detail ($failureMessage -replace "`r?`n", ' | ')

$failed = $results | Where-Object { -not $_.Passed }

foreach ($result in $results) {
    $status = if ($result.Passed) { 'PASS' } else { 'FAIL' }
    Write-Host ("[{0}] {1}: {2}" -f $status, $result.Name, $result.Detail)
}

if ($failed) {
    throw "Agent preflight failed: $($failed.Name -join ', ')"
}

Write-Host '=== Agent Preflight Passed ==='
exit 0
