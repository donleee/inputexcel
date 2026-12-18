[CmdletBinding()]
param(
    [string]$TaskName = "HandwritingReturnSlipApp",
    [string]$BootTaskName = "HandwritingReturnSlipApp-Boot",
    [string]$PythonPath = "C:\Python312\python.exe",
    [int]$Port = 8501,
    [switch]$NoBrowser,
    [switch]$RunNow
)

$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")).Path
$startScript = Join-Path $PSScriptRoot "start-app.ps1"
if (-not (Test-Path -LiteralPath $startScript)) {
    throw "Startup script not found: $startScript"
}

$currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$powershellPath = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
if (-not $powershellPath) {
    $powershellPath = (Get-Command powershell.exe -ErrorAction Stop).Source
}
if (-not (Test-Path -LiteralPath $powershellPath)) {
    $powershellPath = (Get-Command powershell.exe -ErrorAction Stop).Source
}
$browserArgument = if ($NoBrowser) { "" } else { " -OpenBrowser" }
$arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$startScript`" -PythonPath `"$PythonPath`" -Port $Port$browserArgument"
$bootArguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$startScript`" -PythonPath `"$PythonPath`" -Port $Port"
$action = New-ScheduledTaskAction `
    -Execute $powershellPath `
    -Argument $arguments `
    -WorkingDirectory $projectRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $currentUser
$trigger.Delay = "PT10S"
$principal = New-ScheduledTaskPrincipal `
    -UserId $currentUser `
    -LogonType Interactive `
    -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 5)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Principal $principal `
    -Settings $settings `
    -Description "Auto-start handwriting return-slip app from $projectRoot" `
    -Force | Out-Null

$bootAction = New-ScheduledTaskAction `
    -Execute $powershellPath `
    -Argument $bootArguments `
    -WorkingDirectory $projectRoot
$bootTrigger = New-ScheduledTaskTrigger -AtStartup
$bootTrigger.Delay = "PT15S"
$bootPrincipal = New-ScheduledTaskPrincipal `
    -UserId $currentUser `
    -LogonType S4U `
    -RunLevel Limited

Register-ScheduledTask `
    -TaskName $BootTaskName `
    -Action $bootAction `
    -Trigger $bootTrigger `
    -Principal $bootPrincipal `
    -Settings $settings `
    -Description "Start handwriting return-slip service at boot from $projectRoot" `
    -Force | Out-Null

$task = Get-ScheduledTask -TaskName $TaskName
$bootTask = Get-ScheduledTask -TaskName $BootTaskName
Write-Output "AUTOSTART_INSTALLED task=$($task.TaskName) state=$($task.State) user=$currentUser shell=$powershellPath"
Write-Output "BOOT_SERVICE_INSTALLED task=$($bootTask.TaskName) state=$($bootTask.State) logon=S4U"

if ($RunNow) {
    Start-ScheduledTask -TaskName $TaskName
    Write-Output "AUTOSTART_RUNNING task=$TaskName"
}
