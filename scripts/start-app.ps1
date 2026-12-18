[CmdletBinding()]
param(
    [string]$PythonPath = "C:\Python312\python.exe",
    [int]$Port = 8501,
    [switch]$OpenBrowser
)

$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")).Path
$logDir = Join-Path $projectRoot "logs"
$logFile = Join-Path $logDir "app-start.log"
$outLog = Join-Path $logDir "streamlit.out.log"
$errLog = Join-Path $logDir "streamlit.err.log"
$pidFile = Join-Path $logDir "streamlit.pid"
$appUrl = "http://127.0.0.1:$Port"
$healthUrl = "$appUrl/_stcore/health"

New-Item -ItemType Directory -Path $logDir -Force | Out-Null

function Write-StartLog {
    param([string]$Message)
    $line = "{0} [{1}] {2}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $PID, $Message
    Add-Content -LiteralPath $logFile -Value $line -Encoding UTF8
}

function Test-AppHealth {
    try {
        $response = Invoke-WebRequest -Uri $healthUrl -TimeoutSec 2 -UseBasicParsing
        return $response.StatusCode -eq 200 -and $response.Content -match "ok"
    }
    catch {
        return $false
    }
}

try {
    Write-StartLog "Checking handwriting return-slip app"
    if (-not (Test-Path -LiteralPath $PythonPath)) {
        throw "Python not found: $PythonPath"
    }

    if (Test-AppHealth) {
        Write-StartLog "Service already running: $appUrl"
        if ($OpenBrowser) {
            Start-Process -FilePath $appUrl
        }
        exit 0
    }

    $listener = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($listener) {
        throw "Port $Port is occupied by PID $($listener.OwningProcess), and health check failed"
    }

    $env:PYTHONUTF8 = "1"
    $env:PYTHONIOENCODING = "utf-8"
    $arguments = @(
        "-m", "streamlit", "run", "app.py",
        "--server.headless", "true",
        "--server.address", "127.0.0.1",
        "--server.port", "$Port",
        "--browser.gatherUsageStats", "false"
    )

    $process = Start-Process `
        -FilePath $PythonPath `
        -ArgumentList $arguments `
        -WorkingDirectory $projectRoot `
        -WindowStyle Hidden `
        -RedirectStandardOutput $outLog `
        -RedirectStandardError $errLog `
        -PassThru
    Set-Content -LiteralPath $pidFile -Value $process.Id -Encoding ASCII
    Write-StartLog "Started Streamlit PID=$($process.Id)"

    $healthy = $false
    for ($attempt = 1; $attempt -le 60; $attempt++) {
        Start-Sleep -Seconds 1
        if ($process.HasExited) {
            break
        }
        if (Test-AppHealth) {
            $healthy = $true
            break
        }
    }

    if (-not $healthy) {
        $detail = ""
        if (Test-Path -LiteralPath $errLog) {
            $detail = (Get-Content -LiteralPath $errLog -Encoding UTF8 -Tail 20) -join " | "
        }
        throw "Service did not pass health check within 60 seconds. $detail"
    }

    Write-StartLog "Startup succeeded: $appUrl"
    if ($OpenBrowser) {
        Start-Process -FilePath $appUrl
    }
    exit 0
}
catch {
    Write-StartLog "Startup failed: $($_.Exception.Message)"
    exit 1
}
