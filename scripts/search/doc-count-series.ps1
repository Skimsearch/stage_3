<#
.SYNOPSIS
  Search load with a known, increasing number of indexed books (stage 2 feedback: "repeat the
  Search tests with known, increasing document counts while keeping queries and test conditions
  comparable").

.DESCRIPTION
  For each size N (and each repetition) it starts one clean worker with the roles
  crawl,index,search on this machine, seeds the first N books of -BookIds, waits until all N are
  served, generates the expected results for that index, runs the load generator with them and
  stops the worker. Every run starts from empty folders and a new Hazelcast member, so the only
  thing that changes between sizes is the number of books. The sizes are nested: the corpus of
  size N contains the one of every smaller size.

  The books must already be in -DatalakeDir (lab-setup.ps1 unpacks the corpus zip there);
  a missing book would be downloaded from Gutenberg.

  Output:
    results/<Design>-docs<N>-r<RR>/   requests.csv, summary.json, expected.json, docs.txt
    logs/<Design>-docs<N>-r<RR>/      worker logs
    results/<Design>-docs-series.csv  one row per run: design, docs, repetition and the Search metrics

.EXAMPLE
  .\scripts\search\doc-count-series.ps1 -Design A -Sizes 5,10,25 `
    -BookIds 1342,11,84,2701,98,1661,174,345,64317,76,74,5200,1260,768,158,219,1232,43,120,1400,25344,2554,1184,2600,2000
#>
param(
    [ValidateSet("A", "B")][string]$Design = "A",
    [Parameter(Mandatory = $true)][int[]]$BookIds,
    [Parameter(Mandatory = $true)][int[]]$Sizes,
    [int]$Repetitions = 1,
    [string]$Queries = "experiments/queries.txt",
    [string]$DatalakeDir = "data/datalake",
    [int]$Concurrency = 10,
    [int]$WarmupSec = 10,
    [int]$DurationSec = 60,
    [int]$SearchPort = 7003,
    [int]$HzPort = 5701,
    [int]$ReadyTimeoutSec = 300
)

$ErrorActionPreference = "Stop"
Set-Location (Resolve-Path "$PSScriptRoot\..\..")

$python = if (Get-Command python -ErrorAction SilentlyContinue) { "python" } else { "py" }
$base = "http://127.0.0.1:$SearchPort"
$workerId = "series"

foreach ($n in $Sizes) {
    if ($n -lt 1 -or $n -gt $BookIds.Count) { throw "Size $n is not between 1 and the $($BookIds.Count) books given" }
}
if (-not (Test-Path $Queries)) { throw "Query file not found: $Queries" }

function Test-PortFree([int]$port) {
    $c = New-Object System.Net.Sockets.TcpClient
    try { -not ($c.ConnectAsync("127.0.0.1", $port).Wait(300) -and $c.Connected) } catch { $true } finally { $c.Close() }
}

# runs a measurement script; its output is shown only if it fails
function Invoke-Python([string]$what, [string[]]$arguments) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"   # Python writes warnings to stderr; the exit code decides
    try { $output = & $python -I @arguments 2>&1 } finally { $ErrorActionPreference = $previous }
    if ($LASTEXITCODE -ne 0) {
        $output | ForEach-Object { Write-Host "   $_" }
        throw "$what failed"
    }
}

function Get-Status([string]$url) {
    try { return [int](Invoke-WebRequest -UseBasicParsing $url -TimeoutSec 2).StatusCode }
    catch { if ($_.Exception.Response) { return [int]$_.Exception.Response.StatusCode } return 0 }
}

# true once every book is served (/books/{id} answers 200 only on a ready Search)
function Wait-Books([int[]]$ids, [int]$seconds) {
    $deadline = (Get-Date).AddSeconds($seconds)
    $pending = [System.Collections.Generic.List[int]]::new([int[]]$ids)
    while ((Get-Date) -lt $deadline) {
        foreach ($id in @($pending)) {
            if ((Get-Status "$base/books/$id") -eq 200) { [void]$pending.Remove($id) }
        }
        if ($pending.Count -eq 0) { return $true }
        Start-Sleep -Milliseconds 500
    }
    Write-Warning ("Not served after $seconds s: " + ($pending -join ","))
    return $false
}

$seriesCsv = "results/$Design-docs-series.csv"
New-Item -ItemType Directory -Force results | Out-Null
if (-not (Test-Path $seriesCsv)) {
    "design,docs,repetition,run_id,requests,correct,errors,timeouts,correct_queries_per_second,mean_latency_ms,p95_latency_ms,max_latency_ms" |
        Out-File -FilePath $seriesCsv -Encoding ascii
}

foreach ($n in $Sizes) {
    $ids = $BookIds[0..($n - 1)]
    for ($r = 1; $r -le $Repetitions; $r++) {
        $runId = "{0}-docs{1}-r{2:D2}" -f $Design, $n, $r
        $runDir = "results/$runId"
        if (Test-Path $runDir) { throw "$runDir already exists: use other sizes/repetitions or move it away" }
        foreach ($port in @($SearchPort, $HzPort)) {
            if (-not (Test-PortFree $port)) { throw "Port $port is in use: stop the other worker first" }
        }
        Write-Host "== $runId : $n books" -ForegroundColor Cyan

        $work = "data/series/$runId"
        .\scripts\start-worker.ps1 -WorkerId $workerId -Roles "crawl,index,search" -IndexDesign $Design -RunId $runId `
            -HzPort $HzPort -HzMembers "127.0.0.1:$HzPort" -SearchPort $SearchPort `
            -DatalakeDir $DatalakeDir -SharedIndexDir "$work/shared-index" -LocalDir "$work/local" `
            -SeedBooks ($ids -join ",") -Background
        try {
            if (-not (Wait-Books $ids $ReadyTimeoutSec)) { throw "$runId : the $n books were not served in time" }

            # expected results of exactly this index; the load generator creates $runDir itself
            Invoke-Python "$runId : generate_expected.py" @("scripts/expected/generate_expected.py",
                "--url", $base, "--queries", $Queries, "--out", "$work/expected.json")
            Invoke-Python "$runId : load_generator.py" @("scripts/load/load_generator.py",
                "--url", $base, "--queries", $Queries, "--expected", "$work/expected.json",
                "--concurrency", "$Concurrency", "--warmup", "$WarmupSec", "--duration", "$DurationSec",
                "--run-id", $runId, "--out", "results")
            Copy-Item "$work/expected.json" "$runDir/expected.json"
            "docs=$n`nbook_ids=$($ids -join ',')`ndesign=$Design`nqueries=$Queries" |
                Out-File -FilePath "$runDir/docs.txt" -Encoding ascii
        } finally {
            .\scripts\stop-worker.ps1 -WorkerId $workerId -RunId $runId -Force | Out-Null
            $deadline = (Get-Date).AddSeconds(30)
            while (-not ((Test-PortFree $SearchPort) -and (Test-PortFree $HzPort)) -and (Get-Date) -lt $deadline) {
                Start-Sleep -Milliseconds 300
            }
        }

        $s = Get-Content "$runDir/summary.json" -Raw | ConvertFrom-Json
        $row = "$Design,$n,$r,$runId,$($s.requests),$($s.correct),$($s.errors),$($s.timeouts)," +
            "$($s.correct_queries_per_second),$($s.mean_latency_ms),$($s.p95_latency_ms),$($s.max_latency_ms)"
        $row | Add-Content -Path $seriesCsv -Encoding ascii
        Write-Host ("   correct q/s {0}  mean {1} ms  p95 {2} ms  errors {3}" -f `
            $s.correct_queries_per_second, $s.mean_latency_ms, $s.p95_latency_ms, $s.errors) -ForegroundColor Green
    }
}

Write-Host "Series: $seriesCsv" -ForegroundColor Cyan
Get-Content $seriesCsv
