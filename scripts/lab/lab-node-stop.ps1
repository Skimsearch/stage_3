<#
.SYNOPSIS
  Stops everything lab-node.ps1 started on this machine: workers (java), the design A index copy
  and the resource monitor. The design A HTTP server on w1 is kept unless -All is given.
#>
param([switch]$All)

Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    ($_.Name -eq "java.exe" -and $_.CommandLine -like "*worker.jar*") -or
    ($_.CommandLine -like "*sync_index_http*") -or ($_.CommandLine -like "*monitor-node.ps1*") -or
    ($All -and $_.CommandLine -like "*http.server*8000*")
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Write-Host "Stopped workers, index copy and monitor on $env:COMPUTERNAME$(if ($All) { ' (and the HTTP server)' })" -ForegroundColor Green
