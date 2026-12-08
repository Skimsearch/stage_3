<#
.SYNOPSIS
  Run on EVERY machine at the end of each run (and always before leaving the lab: the machines
  are reset). Copies this machine's logs of the run into results/<RunId>/, then commits them to
  a lab branch and pushes, and/or zips them to a USB stick.

.EXAMPLE
  .\scripts\lab\lab-save.ps1 -RunId A-baseline-n2-r01
  .\scripts\lab\lab-save.ps1 -RunId A-baseline-n2-r01 -UsbPath E:\skimsearch-results
  .\scripts\lab\lab-save.ps1 -RunId A-baseline-n2-r01 -UsbPath E:\skimsearch-results -NoPush
#>
param(
    [Parameter(Mandatory = $true)][string]$RunId,
    [string]$Branch = ("lab-results-" + (Get-Date -Format "yyyyMMdd")),
    [string]$UsbPath = "",
    [switch]$NoPush
)

$ErrorActionPreference = "Stop"
$dest = "results/$RunId"
New-Item -ItemType Directory -Force -Path $dest | Out-Null

# worker stdout/stderr, pid files, resources-<COMPUTER>.csv, placement.csv
if (Test-Path "logs/$RunId") {
    $logDest = "$dest/logs-$env:COMPUTERNAME"
    New-Item -ItemType Directory -Force -Path $logDest | Out-Null
    Copy-Item -Path "logs/$RunId/*" -Destination $logDest -Recurse -Force
}

# gateway access log (only exists on the gateway machine). Prefer the log already rotated for
# this run (deploy/gateway/logs/gateway-<RunId>.log); otherwise the current gateway.log. Never
# replace a saved log with a smaller file: after a rotation gateway.log is new and almost empty.
$gwSaved = "$dest/gateway-$env:COMPUTERNAME.log"
$gwSource = $null
if (Test-Path "deploy/gateway/logs/gateway-$RunId.log") {
    $gwSource = "deploy/gateway/logs/gateway-$RunId.log"
} elseif (Test-Path "deploy/gateway/logs/gateway.log") {
    $gwSource = "deploy/gateway/logs/gateway.log"
}
if ($gwSource) {
    $newSize = (Get-Item $gwSource).Length
    $oldSize = if (Test-Path $gwSaved) { (Get-Item $gwSaved).Length } else { -1 }
    if ($newSize -gt $oldSize) {
        Copy-Item $gwSource $gwSaved -Force
    } else {
        Write-Warning "Kept $gwSaved ($oldSize bytes): $gwSource is not larger ($newSize bytes)."
    }
}

$ips = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
    ForEach-Object { $_.IPAddress }) -join ","
"computer=$env:COMPUTERNAME ips=$ips savedAtUtc=$((Get-Date).ToUniversalTime().ToString('o'))" |
    Out-File -FilePath "$dest/machine-$env:COMPUTERNAME.txt" -Encoding utf8

$count = (Get-ChildItem -Path $dest -Recurse -File).Count
Write-Host "results/$RunId now has $count files" -ForegroundColor Green

if ($UsbPath -ne "") {
    New-Item -ItemType Directory -Force -Path $UsbPath | Out-Null
    $zip = Join-Path $UsbPath ("$RunId-$env:COMPUTERNAME.zip")
    Compress-Archive -Path $dest -DestinationPath $zip -Force
    Write-Host "Copied to $zip" -ForegroundColor Green
}

if (-not $NoPush) {
    # every machine pushes to the same lab branch; files never collide because their names
    # carry the computer name, so a rebase is enough when another machine pushed first
    if (-not (git config user.name) -or -not (git config user.email)) {
        Write-Warning "git has no user.name/user.email on this machine: run lab-setup.ps1 first (or git config user.name/user.email)."
    }
    git fetch origin
    $remote = git ls-remote --heads origin $Branch
    if ($remote) { git checkout -B $Branch "origin/$Branch" } else { git checkout -B $Branch }
    git add -- $dest            # *.log under results/ are not ignored (.gitignore)
    git commit -m "results: $RunId from $env:COMPUTERNAME"
    git push -u origin $Branch
    if ($LASTEXITCODE -ne 0) {
        git pull --rebase origin $Branch
        git push -u origin $Branch
    }
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "Push failed: keep the USB copy and push from home."
    } else {
        Write-Host "Pushed to $Branch (open one PR from it to main after the session)" -ForegroundColor Green
    }
}
