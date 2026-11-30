<#
.SYNOPSIS
  Shows where the partitions and the index entries live in the Hazelcast cluster, or measures the
  rebalancing when a worker joins or leaves (see PlacementTool).

.EXAMPLE
  .\scripts\placement.ps1 -Addresses 127.0.0.1:5701
  .\scripts\placement.ps1 -Addresses 192.168.1.10:5701,192.168.1.11:5701 -Watch -RunId B-worker-3nodes-run01
  # now start or stop a worker: the tool prints membership-change and rebalance-done with the times

  The workers must run a worker.jar that contains PlacementProbe, so rebuild and restart them first.
#>
param(
    [string]$Addresses = "127.0.0.1:5701",
    [string]$Cluster = "skimsearch",
    [string]$Maps = "postings-v,books-v",     # "all" for every map
    [switch]$Watch,
    [int]$IntervalMs = 500,
    [int]$DurationSec = 120,
    [string]$RunId = ""                       # if given, writes logs/<RunId>/placement.csv
)

$ErrorActionPreference = "Stop"
$jar = "worker/target/worker.jar"
if (-not (Test-Path $jar)) {
    throw "$jar not found: run .\scripts\build.ps1 first"
}

$javaArgs = @("-cp", $jar, "com.skimsearch.worker.tools.PlacementTool",
    "--addresses", $Addresses, "--cluster", $Cluster, "--maps", $Maps)
if ($Watch) {
    $javaArgs += @("--watch", "--interval-ms", "$IntervalMs", "--duration-sec", "$DurationSec")
}
if ($RunId -ne "") {
    $javaArgs += @("--csv", "logs/$RunId/placement.csv")
}

java @javaArgs
