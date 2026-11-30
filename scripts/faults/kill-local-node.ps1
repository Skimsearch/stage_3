param(
    [Parameter(Mandatory=$true)]
    [string]$RunId,

    [string]$AtUtc = "",

    [string]$Label = "node-failure"
)

$ErrorActionPreference = "Stop"

function Get-EpochMilliseconds {
    return [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
}

if (-not [string]::IsNullOrWhiteSpace($AtUtc)) {
    $target = [DateTimeOffset]::Parse($AtUtc).ToUniversalTime()

    Write-Host "Waiting until UTC $($target.ToString('o'))..." -ForegroundColor Cyan

    while ([DateTimeOffset]::UtcNow -lt $target) {
        Start-Sleep -Milliseconds 100
    }
}

$timestamp = Get-EpochMilliseconds
$computer = $env:COMPUTERNAME

$resultsDir = "results/$RunId"
New-Item -ItemType Directory -Force -Path $resultsDir | Out-Null

$marksFile = "$resultsDir/fault-marks.csv"

if (-not (Test-Path $marksFile)) {
    "ts_ms,node,label,worker_id,pid" |
        Out-File -FilePath $marksFile -Encoding utf8
}

$processes = Get-CimInstance Win32_Process `
    -Filter "Name = 'java.exe'" |
    Where-Object {
        $_.CommandLine -like "*worker.jar*"
    }

if (-not $processes) {
    Write-Warning "No SkimSearch worker processes found on $computer."

    "$timestamp,$computer,$Label,-,-" |
        Add-Content -Path $marksFile

    exit 1
}

foreach ($process in $processes) {

    $workerId = "unknown"

    if ($process.CommandLine -match "-Dworker\.id=([^\s]+)") {
        $workerId = $Matches[1]
    }

    "$timestamp,$computer,$Label,$workerId,$($process.ProcessId)" |
        Add-Content -Path $marksFile

    Stop-Process `
        -Id $process.ProcessId `
        -Force `
        -ErrorAction SilentlyContinue

    Write-Host `
        "Killed worker=$workerId PID=$($process.ProcessId) node=$computer" `
        -ForegroundColor Yellow
}

Write-Host "Fault injected at ts_ms=$timestamp" -ForegroundColor Green
Write-Host "Evidence: $marksFile" -ForegroundColor Green