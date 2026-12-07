<#
.SYNOPSIS
  Starts this machine's worker for one lab run, with every option derived from the run ID and
  scripts/lab/lab-ips.json, so nobody has to type IPs or paths during the session.

.DESCRIPTION
  Run ID: <A|B>-<scenario>-n<N>-r<RR>. The cluster of size N is the first N workers of
  w1..w5 (n3 = w1,w2,w3; n4 = +w4; n5 = +w5). By default w1 has the roles crawl,index and
  w2..w5 search; -Roles gives a node any combination of crawl, index and search (the same
  worker.jar, only the WORKER_ROLES setting changes). Only w1 seeds books (-Corpus).

  Without a shared folder every worker has its own datalake, so a node with crawl or index needs
  the corpus unpacked locally (lab-setup.ps1 -DatalakeZip). In design B that is enough for several
  indexers on different machines, because the index lives in Hazelcast. In design A it is not: an
  indexer builds version N+1 from the last version in ITS folder, so in the lab only w1 may index
  in design A (the script refuses -Roles with index on another node).

  Scenario "ingest" (e.g. A-ingest-n3-r01) measures real downloads: w1 and seed1 use an EMPTY
  datalake of their own for that run (data/datalake-runs/<RunId>) instead of data/datalake, so the
  crawlers download every seeded book from Project Gutenberg. Both run on w1's machine, so they
  share that folder and w1 can index what seed1 downloads.

  Before starting it stops every lab worker (worker.jar), index copy and monitor on this machine,
  so a stale worker never holds the ports. Each run gets fresh local folders.

  Design A without a Windows share (no admin rights in the lab):
    - on w1 it serves data/shared-A over HTTP on port 8000 (started once, kept between runs);
    - on search nodes it starts scripts/lab/sync_index_http.py, which copies each new version
      (file first, manifest last) into data/shared-A-copy/<RunId>, used as SHARED_INDEX_DIR.
  Design B needs neither.

  It also starts monitor-node.ps1 (CPU, memory, network) minimised, except with -Foreground.

.EXAMPLE
  .\scripts\lab\lab-node.ps1 -Node w1 -Run A-baseline-n3-r01
  .\scripts\lab\lab-node.ps1 -Node w2 -Run A-baseline-n3-r01
  .\scripts\lab\lab-node.ps1 -Node seed1 -Run A-freshness-n3-r01     # on w1's machine, adds book 11
  .\scripts\lab\lab-node.ps1 -Node w2 -Run A-propagation-n3-r01 -Foreground   # Ctrl+C = clean leave
  .\scripts\lab\lab-node.ps1 -Node w2 -Run B-roles1-n5-r01 -Roles crawl,index,search -IndexBatchSize 1
  .\scripts\lab\lab-node.ps1 -Node w1 -Run A-ingest-n3-r01                      # empty datalake, downloads the corpus
  .\scripts\lab\lab-node.ps1 -Node seed1 -Run A-ingest-n3-r01 -FreshBooks "11,16,46"
  .\scripts\lab\lab-node-stop.ps1                                     # stop everything on this machine
#>
param(
    [Parameter(Mandatory = $true)][ValidateSet("w1", "w2", "w3", "w4", "w5", "seed1")][string]$Node,
    [Parameter(Mandatory = $true)][string]$Run,
    [string]$Ips = "scripts/lab/lab-ips.json",
    [string]$Corpus = "84,98,1342,1661,2701",
    [string]$FreshBooks = "11",
    [string[]]$Roles = @(),         # e.g. -Roles crawl,index,search; empty = the default of the node
    [int]$IndexBatchSize = 5,       # 1 = one index task per book, so the tasks spread over the indexers
    [switch]$Foreground,
    [switch]$NoMonitor
)

$ErrorActionPreference = "Stop"
Set-Location (Resolve-Path "$PSScriptRoot\..\..")

if ($Run -notmatch '^(A|B)-(baseline|fault1|fault2|fault3|freshness|propagation|roles\d|ingest)-n([3-5])-r(\d\d)$') {
    throw "Run ID '$Run' must look like A-baseline-n3-r01 (design A|B, n3..n5)"
}
$design = $Matches[1]
$scenario = $Matches[2]
$size = [int]$Matches[3]

# -Roles crawl,index,search arrives as an array; "crawl,index,search" (quoted) as one string
$roleList = @($Roles | ForEach-Object { "$_".Split(",") } | ForEach-Object { $_.Trim().ToLowerInvariant() } |
    Where-Object { $_ } | Select-Object -Unique)
if ($roleList.Count -eq 0) {
    if ($Node -eq "w1") { $roleList = @("crawl", "index") }
    elseif ($Node -eq "seed1") { $roleList = @("crawl") }
    else { $roleList = @("search") }
}
foreach ($r in $roleList) {
    if ($r -notin @("crawl", "index", "search")) { throw "Unknown role '$r': use crawl, index and/or search" }
}
$roleText = $roleList -join ","
if ($Node -eq "seed1" -and $roleText -ne "crawl") { throw "seed1 only adds books: its role is always crawl" }
if ($design -eq "A" -and $Node -ne "w1" -and $roleList -contains "index") {
    throw "Design A without a shared folder: only w1 may index (another indexer would not see w1's index versions). Use -Roles crawl or search on $Node."
}

if (-not (Test-Path $Ips)) { throw "Missing $($Ips): create it from scripts/lab/lab-ips.example.json" }
$ip = Get-Content $Ips -Raw | ConvertFrom-Json
$order = @("w1", "w2", "w3", "w4", "w5")
$active = $order[0..($size - 1)]
foreach ($n in @("gateway") + $active) {
    if (-not $ip.$n) { throw "lab-ips.json has no IP for $n" }
}
if ($Node -ne "seed1" -and $active -notcontains $Node) {
    throw "$Node is not part of a cluster of size $size (n$size = $($active -join ','))"
}
$members = ($active | ForEach-Object { "$($ip.$_):5701" }) -join ","
$logDir = "logs/$Run"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

function Stop-Ours {
    # only lab workers (worker.jar): other java programs, such as PropagationProbe, keep running
    Get-CimInstance Win32_Process -Filter "Name = 'java.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like "*worker.jar*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like "*sync_index_http*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Get-CimInstance Win32_Process -Filter "Name = 'powershell.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like "*monitor-node.ps1*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 2
}

function Test-LocalPort([int]$port) {
    $c = New-Object System.Net.Sockets.TcpClient
    try { $c.ConnectAsync("127.0.0.1", $port).Wait(500) -and $c.Connected } catch { $false } finally { $c.Close() }
}

$opts = @{
    WorkerId = $Node
    IndexDesign = $design
    RunId = $Run
    HzMembers = $members
    LocalDir = "data/local/$Run-$Node"
    DatalakeDir = $(if ($scenario -eq "ingest") { "data/datalake-runs/$Run" } else { "data/datalake" })
    Roles = $roleText
    IndexBatchSize = $IndexBatchSize
}

if ($Node -ne "seed1") {
    Stop-Ours
    Remove-Item -Recurse -Force "data/local/$Run-$Node" -ErrorAction SilentlyContinue
}

if ($scenario -eq "ingest" -and $Node -eq "w1") {
    # a fresh, empty datalake for this run: every seeded book must be downloaded
    Remove-Item -Recurse -Force "data/datalake-runs/$Run" -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force -Path "data/datalake-runs/$Run" | Out-Null
}

if ($Node -eq "seed1") {
    $opts.HzPort = 5702
    $opts.HzPublicAddress = "$($ip.w1):5702"
    $opts.HzMembers = "$members,$($ip.w1):5702"
    $opts.SeedBooks = $FreshBooks
    $opts.SharedIndexDir = "data/shared-$design/$Run"
} else {
    $opts.HzPort = 5701
    $opts.HzPublicAddress = "$($ip.$Node):5701"
    if ($Node -eq "w1") { $opts.SeedBooks = $Corpus }

    # where the index versions are written (index role) or read (search role)
    if ($design -eq "B") {
        $opts.SharedIndexDir = "data/shared-B/$Run"
    } else {
        $opts.SharedIndexDir = "data/shared-A/$Run"
        if ($roleList -contains "index") {
            New-Item -ItemType Directory -Force -Path "data/shared-A" | Out-Null
            if (-not (Test-LocalPort 8000)) {
                Start-Process -FilePath "python" -ArgumentList @("-m", "http.server", "8000", "--directory", "data/shared-A") `
                    -WindowStyle Minimized | Out-Null
                Write-Host "HTTP server for design A started on port 8000 (minimised window, keep it open)" -ForegroundColor Cyan
            }
        } elseif ($roleList -contains "search") {
            # no index role here: keep a local copy of w1's versions, downloaded over HTTP
            $copy = "data/shared-A-copy/$Run"
            New-Item -ItemType Directory -Force -Path $copy | Out-Null
            $sync = Start-Process -FilePath "python" -PassThru -WindowStyle Hidden `
                -ArgumentList @("scripts/lab/sync_index_http.py", "--url", "http://$($ip.w1):8000/$Run", "--dir", $copy) `
                -RedirectStandardOutput "$logDir/sync-$Node.log" -RedirectStandardError "$logDir/sync-$Node.err.log"
            Write-Host "Index copy from w1 started (PID $($sync.Id), log $logDir/sync-$Node.log)" -ForegroundColor Cyan
            $opts.SharedIndexDir = $copy
        }
    }

    if ($roleList -contains "search") {
        $opts.SearchPort = 7003
        $opts.SearchAdvertiseHost = $ip.$Node
        $opts.ConsulUrl = "http://$($ip.gateway):8500"
    }
    if (($roleList -contains "crawl" -or $roleList -contains "index") -and $scenario -ne "ingest" -and
        -not (Test-Path "data/datalake/batch")) {
        Write-Warning "$Node has the role crawl/index but data/datalake has no corpus: run lab-setup.ps1 -DatalakeZip first."
    }
}

if (-not $Foreground) {
    $opts.Background = $true
    if (-not $NoMonitor -and $Node -ne "seed1") {
        Start-Process -FilePath "powershell" -WindowStyle Minimized -ArgumentList @(
            "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "scripts/monitor-node.ps1", "-RunId", $Run) | Out-Null
    }
}

Write-Host "== $Node  run=$Run  design=$design  roles=$roleText  cluster=$members" -ForegroundColor Cyan
& .\scripts\start-worker.ps1 @opts

if ($Foreground) { return }

if (-not ($roleList -contains "search")) {
    Start-Sleep -Seconds 15
    Write-Host "-- last events of $($Node):" -ForegroundColor Cyan
    Select-String -Path "$logDir/stdout-$Node.log" -Pattern "event=" -ErrorAction SilentlyContinue |
        Select-Object -Last 8 | ForEach-Object { "   " + $_.Line }
    Write-Host "Expected: hazelcast-joined, task-claimed, index-candidate-announced (and later index-version-published)." -ForegroundColor Gray
} else {
    Write-Host "Waiting until this Search is ready (up to 3 min; it needs w1 to have published a version)..." -ForegroundColor Cyan
    $deadline = (Get-Date).AddMinutes(3)
    $ready = $false
    while ((Get-Date) -lt $deadline) {
        try {
            $code = (Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:7003/health/ready" -TimeoutSec 2).StatusCode
            if ($code -eq 200) { $ready = $true; break }
        } catch { }
        Start-Sleep -Seconds 2
    }
    if ($ready) {
        Write-Host "READY: $Node answers 200 on /health/ready" -ForegroundColor Green
    } else {
        Write-Warning "$Node is not ready after 3 min. Check: Get-Content $logDir/sync-$Node.err.log -Tail 5 ; Select-String -Path $logDir/stdout-$Node.log -Pattern event= | Select-Object -Last 10"
    }
}
