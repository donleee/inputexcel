[CmdletBinding()]
param(
    [string]$TaskName = "HandwritingReturnSlipApp",
    [string]$BootTaskName = "HandwritingReturnSlipApp-Boot"
)

$ErrorActionPreference = "Stop"
foreach ($name in @($TaskName, $BootTaskName)) {
    $task = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if ($null -eq $task) {
        Write-Output "AUTOSTART_NOT_PRESENT task=$name"
        continue
    }
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
    Write-Output "AUTOSTART_REMOVED task=$name"
}
