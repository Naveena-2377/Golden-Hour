# Starts the local Golden Hour website.
#
# Default (single origin, reachable from this laptop and from phones on the same private Wi-Fi):
#   http://127.0.0.1:8000/          laptop
#   http://<LAN IP>:8000/           phone over http (page loads; Chrome blocks mic and GPS on http)
#   https://<LAN IP>:8443/          phone over https (mic and GPS work once the local CA is trusted)
# The API serves the phone app (helper PWA) at / and the Gap Map dashboard at /gaps/, both calling the same origin.
#   powershell -ExecutionPolicy Bypass -File scripts/start-local.ps1            (uses existing builds)
#   powershell -ExecutionPolicy Bypass -File scripts/start-local.ps1 -Rebuild   (rebuilds the two apps first)
#   powershell -ExecutionPolicy Bypass -File scripts/start-local.ps1 -LanIp 192.168.1.23   (if the laptop's LAN IP changed)
# Development with hot reload (helper :5173, dashboard :5174, both proxying the API on :8000; no https):
#   powershell -ExecutionPolicy Bypass -File scripts/start-local.ps1 -Dev
# Stop with scripts/stop-local.ps1. Provider keys are read by the API from api/.env (never printed).
# Phone access needs the firewall rule: scripts/open-lan-firewall.ps1 (run once as administrator).
param([switch]$Rebuild, [switch]$Dev, [string]$LanIp = '192.168.1.5')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$runDir = Join-Path $root 'logs/run'
New-Item -ItemType Directory -Force -Path $runDir | Out-Null
$python = Join-Path $root '.venv/Scripts/python.exe'
if (-not (Test-Path $python)) { throw "Python venv not found at $python. Create it and install the project first." }

$certDir = Join-Path $root '.dev-certs'
$lanCrt = Join-Path $certDir 'lan.crt'
$lanKey = Join-Path $certDir 'lan.key'
$useHttps = -not $Dev
if ($useHttps -and -not ((Test-Path $lanCrt) -and (Test-Path $lanKey))) {
  Write-Output 'No LAN certificate yet: creating one (scripts/make-lan-cert.ps1)...'
  & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'scripts/make-lan-cert.ps1') -LanIp $LanIp
  if ($LASTEXITCODE) { throw 'certificate creation failed' }
}

function Test-PortFree([int]$port) { -not (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) }
$ports = @(8000); if ($Dev) { $ports += 5173, 5174 } else { $ports += 8443 }
foreach ($port in $ports) { if (-not (Test-PortFree $port)) { throw "Port $port is already in use. Run scripts/stop-local.ps1 first." } }

if (-not $Dev) {
  $helperDist = Join-Path $root 'web/helper/dist-live/index.html'
  $dashDist = Join-Path $root 'web/dashboard/dist-live/index.html'
  if ($Rebuild -or -not (Test-Path $helperDist) -or -not (Test-Path $dashDist)) {
    Write-Output 'Building same-origin helper and dashboard (--mode live: .env.live sets VITE_API_BASE empty)...'
    Push-Location (Join-Path $root 'web/helper'); cmd /c 'pnpm exec vite build --mode live --outDir dist-live --emptyOutDir'; if ($LASTEXITCODE) { throw 'helper build failed' }; Pop-Location
    Push-Location (Join-Path $root 'web/dashboard'); cmd /c 'pnpm exec vite build --mode live --base ./ --outDir dist-live --emptyOutDir'; if ($LASTEXITCODE) { throw 'dashboard build failed' }; Pop-Location
  }
}

# Both API processes serve the same app. Port 8000 is plain http (laptop, and the phone's basic page).
# Port 8443 is the same app over https: Chrome on a phone only allows mic and GPS on a secure origin.
$env:GOLDEN_HOUR_SERVE_WEB = if ($Dev) { '0' } else { '1' }
$api = Start-Process -FilePath $python -ArgumentList '-m', 'uvicorn', 'api.main:app', '--host', '0.0.0.0', '--port', '8000' `
  -WorkingDirectory $root -RedirectStandardOutput (Join-Path $runDir 'api.log') -RedirectStandardError (Join-Path $runDir 'api.err.log') -PassThru -WindowStyle Hidden
$pids = @{ api = $api.Id }
if ($useHttps) {
  # One quoted argument string: the project path contains spaces, and an array would split the certificate paths.
  $httpsArgs = '-m uvicorn api.main:app --host 0.0.0.0 --port 8443 --ssl-certfile "{0}" --ssl-keyfile "{1}"' -f $lanCrt, $lanKey
  $https = Start-Process -FilePath $python -ArgumentList $httpsArgs `
    -WorkingDirectory $root -RedirectStandardOutput (Join-Path $runDir 'api-https.log') -RedirectStandardError (Join-Path $runDir 'api-https.err.log') -PassThru -WindowStyle Hidden
  $pids.https = $https.Id
}
Remove-Item Env:GOLDEN_HOUR_SERVE_WEB -ErrorAction SilentlyContinue

if ($Dev) {
  $helper = Start-Process -FilePath 'cmd.exe' -ArgumentList '/c', 'pnpm --filter helper dev -- --strictPort' `
    -WorkingDirectory $root -RedirectStandardOutput (Join-Path $runDir 'helper.log') -RedirectStandardError (Join-Path $runDir 'helper.err.log') -PassThru -WindowStyle Hidden
  $dashboard = Start-Process -FilePath 'cmd.exe' -ArgumentList '/c', 'pnpm --filter dashboard dev -- --strictPort' `
    -WorkingDirectory $root -RedirectStandardOutput (Join-Path $runDir 'dashboard.log') -RedirectStandardError (Join-Path $runDir 'dashboard.err.log') -PassThru -WindowStyle Hidden
  $pids.helper = $helper.Id; $pids.dashboard = $dashboard.Id
}
$pids | ConvertTo-Json | Set-Content -Path (Join-Path $runDir 'pids.json') -Encoding UTF8

# curl.exe (Windows 10+) does the check: Windows PowerShell 5.1 has no -SkipCertificateCheck, and the https
# listener uses the local CA, which is not in the Windows store. -k applies to this local readiness check only.
function Wait-Http([string]$url, [int]$seconds) {
  $deadline = (Get-Date).AddSeconds($seconds)
  while ((Get-Date) -lt $deadline) {
    $code = & curl.exe -sk -o NUL -w '%{http_code}' --max-time 3 $url 2>$null
    if ($code -eq '200') { return $true }
    Start-Sleep -Milliseconds 800
  }
  return $false
}
$status = [ordered]@{ 'API (packs)' = Wait-Http 'http://127.0.0.1:8000/v1/packs/corridor-x/manifest' 60 }
if ($Dev) {
  $status['Helper dev'] = Wait-Http 'http://localhost:5173/' 90
  $status['Dashboard dev'] = Wait-Http 'http://localhost:5174/' 90
} else {
  $status['Helper (phone app)'] = Wait-Http 'http://127.0.0.1:8000/' 30
  $status['Gap Map dashboard'] = Wait-Http 'http://127.0.0.1:8000/gaps/' 30
  $status['HTTPS (8443)'] = Wait-Http 'https://127.0.0.1:8443/v1/packs/corridor-x/manifest' 30
}
$status.GetEnumerator() | ForEach-Object { Write-Output ("{0,-20} {1}" -f $_.Key, $(if ($_.Value) { 'READY' } else { 'NOT READY (see logs/run)' })) }
Write-Output ''
if ($Dev) {
  Write-Output 'Helper (phone app):   http://localhost:5173/'
  Write-Output 'Dashboard (gap map):  http://localhost:5174/'
} else {
  Write-Output 'Laptop:               http://127.0.0.1:8000/   and   http://127.0.0.1:8000/gaps/'
  Write-Output "Phone (http):         http://${LanIp}:8000/"
  Write-Output "Phone (https, mic+GPS): https://${LanIp}:8443/"
  Write-Output 'Phone CA file:        .dev-certs/golden-hour-local-ca.crt  (see README "Phone access over Wi-Fi")'
}
Write-Output 'API docs:             http://127.0.0.1:8000/docs'
Write-Output 'Logs and PIDs:        logs/run/'
