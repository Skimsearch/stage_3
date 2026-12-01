<#
.SYNOPSIS
  Samples CPU, memory and network of this machine, and the CPU/memory of the worker JVMs,
  and appends one CSV row per sample to logs/<RunId>/resources-<COMPUTERNAME>.csv.

.DESCRIPTION
  Run it on every lab computer while an experiment is running, with the same RunId as the workers:
    .\scripts\monitor-node.ps1 -RunId B-worker-3nodes-run01
  Stop it with Ctrl+C, or give -DurationSec.

  It reads the WMI performance classes (Win32_PerfFormattedData_*), whose names do not depend on
  the Windows language (the Get-Counter paths do). The network columns add up the physical network
  interfaces, so traffic between two workers on the SAME computer (loopback) is not counted.

  Columns: ts, host, cpu_pct (whole machine), mem_used_mb, mem_total_mb, net_rx_kb_s, net_tx_kb_s,
           java_procs, java_cpu_pct (of the whole machine, all worker JVMs), java_ws_mb.
#>
param(
    [Parameter(Mandatory=$true)][string]$RunId,
    [int]$IntervalSec = 2,
    [int]$DurationSec = 0,                 # 0 = until Ctrl+C
    [string]$ProcessMatch = "worker.jar"   # text looked for in the command line of java.exe
)

$ErrorActionPreference = "Stop"

$dir = Join-Path "logs" $RunId
New-Item -ItemType Directory -Force $dir | Out-Null
$file = Join-Path $dir ("resources-" + $env:COMPUTERNAME + ".csv")
if (-not (Test-Path $file)) {
    "ts,host,cpu_pct,mem_used_mb,mem_total_mb,net_rx_kb_s,net_tx_kb_s,java_procs,java_cpu_pct,java_ws_mb" |
        Out-File -FilePath $file -Encoding utf8
}

$cores = (Get-CimInstance Win32_ComputerSystem).NumberOfLogicalProcessors
$end = if ($DurationSec -gt 0) { (Get-Date).AddSeconds($DurationSec) } else { [datetime]::MaxValue }
Write-Host "Sampling every $IntervalSec s into $file (Ctrl+C to stop)"

while ((Get-Date) -lt $end) {
    $cpu = (Get-CimInstance Win32_PerfFormattedData_PerfOS_Processor -Filter "Name='_Total'").PercentProcessorTime

    $os = Get-CimInstance Win32_OperatingSystem
    $memTotalMb = [math]::Round($os.TotalVisibleMemorySize / 1024)
    $memUsedMb = $memTotalMb - [math]::Round($os.FreePhysicalMemory / 1024)

    $nics = @(Get-CimInstance Win32_PerfFormattedData_Tcpip_NetworkInterface)
    $rx = [math]::Round((($nics | Measure-Object BytesReceivedPersec -Sum).Sum) / 1024)
    $tx = [math]::Round((($nics | Measure-Object BytesSentPersec -Sum).Sum) / 1024)

    $pids = @(Get-CimInstance Win32_Process -Filter "Name = 'java.exe'" |
        Where-Object { $_.CommandLine -like "*$ProcessMatch*" } |
        ForEach-Object { $_.ProcessId })
    $javaCpu = 0
    $javaWsMb = 0
    if ($pids.Count -gt 0) {
        $perf = @(Get-CimInstance Win32_PerfFormattedData_PerfProc_Process |
            Where-Object { $pids -contains $_.IDProcess })
        # PercentProcessorTime of a process is relative to ONE core, so divide by the core count
        $javaCpu = [math]::Round((($perf | Measure-Object PercentProcessorTime -Sum).Sum) / $cores)
        $javaWsMb = [math]::Round((($perf | Measure-Object WorkingSet -Sum).Sum) / 1MB)
    }

    $ts = (Get-Date).ToUniversalTime().ToString("o")
    "$ts,$($env:COMPUTERNAME),$cpu,$memUsedMb,$memTotalMb,$rx,$tx,$($pids.Count),$javaCpu,$javaWsMb" |
        Out-File -FilePath $file -Encoding utf8 -Append

    Start-Sleep -Seconds $IntervalSec
}
