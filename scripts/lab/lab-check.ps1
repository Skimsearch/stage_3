<#
.SYNOPSIS
  First thing to run on every lab machine: shows this machine's IP, checks the tools the
  campaign needs, tests the cluster ports of the other machines and records the clock offset.

.EXAMPLE
  .\scripts\lab\lab-check.ps1
  .\scripts\lab\lab-check.ps1 -Peers 10.0.0.11,10.0.0.12 -TimeRef 10.0.0.11

  Writes lab-check-<COMPUTERNAME>.txt in results/lab-check/ (commit it with the first run).
#>
param(
    [string[]]$Peers = @(),                       # IPs of the other lab machines
    [int[]]$Ports = @(5701, 5702, 7003, 8500, 8080),    # Hazelcast (5702: temporary seed worker), Search, Consul, gateway
    [string]$TimeRef = "",                         # IP of the indexer machine, for the clock offset
    [string]$OutDir = "results/lab-check"
)

$lines = New-Object System.Collections.Generic.List[string]

# Test-NetConnection waits ~21 s for every port a firewall drops; this gives up after 1 s
function Test-Port([string]$hostName, [int]$port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $client.ConnectAsync($hostName, $port).Wait(1000) -and $client.Connected
    } catch {
        $false
    } finally {
        $client.Close()
    }
}
function Say([string]$text, [string]$color = "White") {
    Write-Host $text -ForegroundColor $color
    $lines.Add($text)
}

Say "== $env:COMPUTERNAME  $((Get-Date).ToUniversalTime().ToString('o'))" "Cyan"

Say "-- IPv4 addresses" "Cyan"
# the adapter with a default gateway is the real network; others (e.g. VirtualBox 192.168.56.1) are not
$main = (Get-NetIPConfiguration -ErrorAction SilentlyContinue |
    Where-Object { $_.IPv4DefaultGateway -ne $null -and $_.NetAdapter.Status -eq "Up" } |
    Select-Object -First 1).IPv4Address.IPAddress
Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
    ForEach-Object {
        if ($_.IPAddress -eq $main) {
            Say ("   " + $_.IPAddress + "  (" + $_.InterfaceAlias + ")  <- use this one for -HzPublicAddress and -SearchAdvertiseHost") "Green"
        } else {
            Say ("   " + $_.IPAddress + "  (" + $_.InterfaceAlias + ")  (no default gateway: not the lab network)") "Gray"
        }
    }

Say "-- Tools" "Cyan"
$tools = @(
    @{ Name = "java";            Args = @("-version") },
    @{ Name = "mvn";             Args = @("-v") },
    @{ Name = "python";          Args = @("--version") },
    @{ Name = "py";              Args = @("--version") },
    @{ Name = "git";             Args = @("--version") },
    @{ Name = "consul";          Args = @("version") },
    @{ Name = "consul-template"; Args = @("-v") },
    @{ Name = "nginx";           Args = @("-v") }
)
foreach ($t in $tools) {
    $cmd = Get-Command $t.Name -ErrorAction SilentlyContinue
    if (-not $cmd) {
        Say ("   MISSING  " + $t.Name) "Yellow"
        continue
    }
    $out = (& $t.Name @($t.Args) 2>&1 | Select-Object -First 1) -join " "
    Say ("   ok       " + $t.Name + "  " + $out) "Green"
}
Say "   (python or py is enough; consul, consul-template and nginx only on the gateway machine;" "Gray"
Say "    mvn only if you build here)" "Gray"

Say "-- Built jars" "Cyan"
foreach ($jar in @("worker/target/worker.jar")) {    # the only jar the lab runs need
    if (Test-Path $jar) { Say ("   ok       " + $jar) "Green" } else { Say ("   MISSING  " + $jar) "Yellow" }
}

if ($Peers.Count -gt 0) {
    Say "-- Ports of the other machines (a port is only open once its service runs there)" "Cyan"
    foreach ($peer in $Peers) {
        foreach ($port in $Ports) {
            $ok = Test-Port $peer $port
            $state = if ($ok) { "open  " } else { "CLOSED" }
            $color = if ($ok) { "Green" } else { "Yellow" }
            Say ("   " + $state + " " + $peer + ":" + $port) $color
        }
    }
    Say "   CLOSED while the service is running there = firewall: ask for the ports to be opened." "Gray"
}

if ($TimeRef -ne "") {
    Say "-- Clock offset against $TimeRef (w32tm, 5 samples)" "Cyan"
    $raw = w32tm /stripchart /computer:$TimeRef /samples:5 /dataonly 2>&1
    $raw | ForEach-Object { Say ("   " + $_) }
    Say "   Copy the typical offset into the run notes. Check its sign once by comparing both clocks;" "Gray"
    Say "   for freshness runs prefer running the load generator on the indexer machine (offset 0)." "Gray"
}

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$file = Join-Path $OutDir ("lab-check-" + $env:COMPUTERNAME + ".txt")
$lines | Out-File -FilePath $file -Encoding utf8
Write-Host "Saved: $file" -ForegroundColor Cyan
