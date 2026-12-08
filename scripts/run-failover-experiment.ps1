param(
    [string]$RunId = "A-worker-2nodes-run04",
    [int]$NumBooks = 6,
    [long]$LeaseTtlMs = 4000,
    [long]$LeaseRenewMs = 1500,
    [long]$ReaperIntervalMs = 500
)

$ErrorActionPreference = "Stop"

# 1. Stop any worker left from a previous run
Get-CimInstance Win32_Process -Filter "Name = 'java.exe' AND CommandLine LIKE '%worker.jar%'" |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

# Remove previous logs if the same RunId is repeated
if (Test-Path "logs/$RunId") {
    Remove-Item -Recurse -Force "logs/$RunId"
}

$seed = (1..$NumBooks) -join ","

# 2. Start w1 and w2
.\scripts\start-worker.ps1 -WorkerId w1 -Roles crawl -RunId $RunId -HzPort 5701 `
    -LeaseTtlMs $LeaseTtlMs -LeaseRenewMs $LeaseRenewMs -ReaperIntervalMs $ReaperIntervalMs -Background

.\scripts\start-worker.ps1 -WorkerId w2 -Roles crawl -RunId $RunId -HzPort 5702 `
    -LeaseTtlMs $LeaseTtlMs -LeaseRenewMs $LeaseRenewMs -ReaperIntervalMs $ReaperIntervalMs -SeedBooks $seed -Background

# 3. Wait for the moment w2 claims its first task
$w2Log = "logs/$RunId/worker-w2.log"
$deadline = (Get-Date).AddSeconds(30)
$claimed = $false
while ((Get-Date) -lt $deadline) {
    if ((Test-Path $w2Log) -and (Select-String -Path $w2Log -Pattern "event=task-claimed" -Quiet)) {
        $claimed = $true
        break
    }
    Start-Sleep -Milliseconds 150
}

if (-not $claimed) {
    throw "w2 did not claim any task within 30 seconds."
}

# 4. Wait 400 ms (w2 is in the middle of a 1500 ms task) and kill w2
Start-Sleep -Milliseconds 400
.\scripts\stop-worker.ps1 -WorkerId w2 -RunId $RunId -Force

# 5. Wait until w1 sees the expired lease, takes over the orphaned task and completes the $NumBooks tasks
$maxWaitSec = [math]::Ceiling($LeaseTtlMs / 1000.0) + ($NumBooks * 2) + 10
$waitDeadline = (Get-Date).AddSeconds($maxWaitSec)
while ((Get-Date) -lt $waitDeadline) {
    $completed = (Select-String -Path "logs/$RunId/worker-*.log" -Pattern "event=task-completed" | Measure-Object).Count
    if ($completed -ge $NumBooks) {
        break
    }
    Start-Sleep -Milliseconds 500
}

# 6. Stop w1 cleanly and build the tables
.\scripts\stop-worker.ps1 -WorkerId w1 -RunId $RunId
Start-Sleep -Seconds 1
java scripts/worker/AnalyzeWorkerLogs.java $RunId