<#
.SYNOPSIS
  Prepares a freshly reset lab machine: unpacks the fixed corpus into the datalake, counts the
  complete books, builds the jars if they are not there and, on the machine that hosts it,
  shares the design A index folder with the other machines.

.EXAMPLE
  # every machine with an index or crawl role (the corpus zip comes from the USB stick)
  .\scripts\lab\lab-setup.ps1 -DatalakeZip E:\skimsearch-corpus.zip

  # the machine that hosts the shared design A index folder (needs an administrator console)
  .\scripts\lab\lab-setup.ps1 -DatalakeZip E:\skimsearch-corpus.zip -ShareFolder C:\skimsearch-share

  # jars copied from the USB stick instead of building, with your git name for the result commits
  .\scripts\lab\lab-setup.ps1 -DatalakeZip E:\skimsearch-corpus.zip -SkipBuild -GitName "Karla" -GitEmail "karla@example.com"
#>
param(
    [string]$DatalakeZip = "",
    [string]$DatalakeDir = "data/datalake",
    [string]$ShareFolder = "",
    [string]$ShareName = "skimsearch",
    [string]$GitName = "",                         # e.g. "Karla" (only sets this repo's config)
    [string]$GitEmail = "",
    [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"

if ($DatalakeZip -ne "") {
    if (-not (Test-Path $DatalakeZip)) { throw "Corpus zip not found: $DatalakeZip" }
    $tmp = "data/_corpus-unzip"
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
    Expand-Archive -Path $DatalakeZip -DestinationPath $tmp -Force

    # the datalake is the folder that contains "batch", wherever the zip put it
    $batch = Get-ChildItem -Path $tmp -Recurse -Directory -Filter batch | Select-Object -First 1
    if (-not $batch) { throw "The zip has no 'batch' folder: it is not a datalake" }

    Remove-Item -Recurse -Force $DatalakeDir -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force -Path (Split-Path $DatalakeDir -Parent) | Out-Null
    Move-Item -Path $batch.Parent.FullName -Destination $DatalakeDir
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue

    $headers = Get-ChildItem -Path "$DatalakeDir/batch" -Recurse -Filter "*.header.txt"
    $complete = @($headers | Where-Object {
        Test-Path (Join-Path $_.DirectoryName ($_.Name -replace '\.header\.txt$', '.body.txt'))
    })
    $ids = $complete | ForEach-Object { [int]($_.Name -replace '\.header\.txt$', '') } | Sort-Object
    Write-Host "Datalake: $DatalakeDir  complete books: $($complete.Count)  (incomplete: $($headers.Count - $complete.Count))" -ForegroundColor Green
    Write-Host ("Book IDs (for -SeedBooks): " + ($ids -join ",")) -ForegroundColor Green
}

# a freshly reset machine has no git identity, and without it lab-save.ps1 cannot commit
if (-not (git config user.name)) {
    if ($GitName -ne "") { git config user.name $GitName } else { git config user.name "skimsearch-lab-$env:COMPUTERNAME" }
}
if (-not (git config user.email)) {
    if ($GitEmail -ne "") { git config user.email $GitEmail } else { git config user.email "lab-$($env:COMPUTERNAME.ToLower())@skimsearch.invalid" }
}
Write-Host "git identity in this repo: $(git config user.name) <$(git config user.email)>" -ForegroundColor Green

if (-not $SkipBuild) {
    if (-not (Test-Path "worker/target/worker.jar")) {
        Write-Host "Building (mvn clean package)..." -ForegroundColor Cyan
        & .\scripts\build.ps1
    } else {
        Write-Host "worker/target/worker.jar already present, not rebuilding" -ForegroundColor Green
    }
}

if ($ShareFolder -ne "") {
    New-Item -ItemType Directory -Force -Path (Join-Path $ShareFolder "shared-index") | Out-Null
    try {
        # "Everyone" is "Todos" on a Spanish Windows: use the well-known SID, which is the same everywhere
        $everyone = (New-Object System.Security.Principal.SecurityIdentifier "S-1-1-0").Translate(
            [System.Security.Principal.NTAccount]).Value
        if (-not (Get-SmbShare -Name $ShareName -ErrorAction SilentlyContinue)) {
            New-SmbShare -Name $ShareName -Path $ShareFolder -FullAccess $everyone -ErrorAction Stop | Out-Null
        }
        # the share permission is not enough: the folder itself must also let everyone write
        icacls $ShareFolder /grant "*S-1-1-0:(OI)(CI)F" /T | Out-Null
        if (-not (Get-SmbShare -Name $ShareName -ErrorAction SilentlyContinue)) { throw "the share was not created" }
        $ip = (Get-NetIPConfiguration |
            Where-Object { $_.IPv4DefaultGateway -ne $null -and $_.NetAdapter.Status -eq "Up" } |
            Select-Object -First 1).IPv4Address.IPAddress
        Write-Host "Shared: \\$ip\$ShareName  (design A: -SharedIndexDir \\$ip\$ShareName\shared-index on every machine)" -ForegroundColor Green
        Write-Host "Check from another machine: Test-Path \\$ip\$ShareName\shared-index  (must print True)" -ForegroundColor Green
    } catch {
        Write-Warning "Could not create the share ($($_.Exception.Message)). Needs an administrator console. Without a share, design A uses scripts/lab/sync_index_http.py (lab-node.ps1 does it)."
    }
}
