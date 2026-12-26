# Stops the stack started by scripts/start-local.ps1 (only the PIDs recorded in logs/run/pids.json).
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$pidFile = Join-Path $root 'logs/run/pids.json'
if (-not (Test-Path $pidFile)) { Write-Output 'No recorded processes (logs/run/pids.json missing).' }
$pids = if (Test-Path $pidFile) { Get-Content $pidFile -Raw | ConvertFrom-Json } else { @{} }
function Get-TreeIds([int]$rootId) {
  # Recursive descendants (cmd -> pnpm -> node/vite), deepest first, so parents do not respawn children.
  $all = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue
  $ids = @(); $queue = @($rootId)
  while ($queue.Count -gt 0) {
    $current = $queue[0]; $queue = @($queue | Select-Object -Skip 1)
    $kids = @($all | Where-Object { $_.ParentProcessId -eq $current } | ForEach-Object { [int]$_.ProcessId })
    $ids += $kids; $queue += $kids
  }
  [array]::Reverse($ids)
  return @($ids + $rootId)
}
foreach ($name in 'api', 'https', 'helper', 'dashboard') {
  $id = [int]$pids.$name
  if ($id) {
    foreach ($t in Get-TreeIds $id) { Stop-Process -Id $t -Force -ErrorAction SilentlyContinue }
    Write-Output "stopped $name (pid $id and children)"
  }
}
# Also free the service ports if a leftover listener from this stack remains.
foreach ($port in 8000, 8443, 5173, 5174) {
  Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object {
    $cmd = [string](Get-CimInstance Win32_Process -Filter "ProcessId=$_").CommandLine
    if ($cmd -match 'Golden-Hour') { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue; Write-Output "freed port $port (pid $_)" }
  }
}
if (Test-Path $pidFile) { Remove-Item $pidFile -ErrorAction SilentlyContinue }
