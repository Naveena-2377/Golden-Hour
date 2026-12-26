# Creates a private certificate authority (CA) and a server certificate for the laptop's LAN IP.
# Mobile Chrome only allows microphone and GPS on a secure origin (https), so the phone needs https://<LAN IP>:8443.
#
# Output goes to .dev-certs/ (git-ignored):
#   golden-hour-local-ca.crt  <- the ONLY file to copy to the phone (public certificate, install as a CA)
#   golden-hour-local-ca.key  <- CA private key. Stays on this laptop. Never copy it anywhere.
#   lan.crt / lan.key         <- server certificate used by uvicorn on port 8443.
#
# Usage: powershell -ExecutionPolicy Bypass -File scripts/make-lan-cert.ps1 [-LanIp 192.168.1.5] [-Force]
# The CA is created once and reused, so a phone that already trusts it keeps working when the server certificate is re-issued.
# If the laptop's LAN IP changes, re-run with the new -LanIp (the server certificate must name the IP the phone uses).
param([string]$LanIp = '192.168.1.5', [switch]$Force)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$dir = Join-Path $root '.dev-certs'
New-Item -ItemType Directory -Force -Path $dir | Out-Null

$caCrt = Join-Path $dir 'golden-hour-local-ca.crt'
$caKey = Join-Path $dir 'golden-hour-local-ca.key'
$lanKey = Join-Path $dir 'lan.key'
$lanCrt = Join-Path $dir 'lan.crt'
$lanCsr = Join-Path $dir 'lan.csr'
$extFile = Join-Path $dir 'lan.ext'

if ((Test-Path $lanCrt) -and (Test-Path $lanKey) -and -not $Force) {
  Write-Output 'Server certificate already exists in .dev-certs (use -Force to re-issue for the current -LanIp).'
  exit 0
}

$openssl = (Get-Command openssl -ErrorAction SilentlyContinue).Source
if (-not $openssl) { $openssl = 'C:\Program Files\Git\usr\bin\openssl.exe' }
if (-not (Test-Path $openssl)) { throw 'openssl not found. Install Git for Windows (includes openssl) or add openssl to PATH.' }

if (-not (Test-Path $caCrt) -or -not (Test-Path $caKey)) {
  Write-Output 'Creating local certificate authority (valid 825 days)...'
  & $openssl req -x509 -newkey rsa:2048 -nodes -keyout $caKey -out $caCrt -days 825 -subj '/CN=Golden Hour Local Dev CA' `
    -addext 'basicConstraints=critical,CA:TRUE' -addext 'keyUsage=critical,keyCertSign,cRLSign'
  if ($LASTEXITCODE) { throw 'CA creation failed' }
}

Set-Content -Path $extFile -Encoding ASCII -Value @(
  'basicConstraints=CA:FALSE',
  'keyUsage=critical,digitalSignature,keyEncipherment',
  'extendedKeyUsage=serverAuth',
  "subjectAltName=IP:$LanIp,IP:127.0.0.1,DNS:localhost"
)
Write-Output "Issuing server certificate for $LanIp, 127.0.0.1 and localhost (valid 397 days)..."
& $openssl req -newkey rsa:2048 -nodes -keyout $lanKey -out $lanCsr -subj "/CN=$LanIp"
if ($LASTEXITCODE) { throw 'server key/CSR creation failed' }
& $openssl x509 -req -in $lanCsr -CA $caCrt -CAkey $caKey -CAcreateserial -out $lanCrt -days 397 -extfile $extFile
if ($LASTEXITCODE) { throw 'server certificate signing failed' }
Remove-Item $lanCsr, $extFile, (Join-Path $dir 'golden-hour-local-ca.srl') -ErrorAction SilentlyContinue
Write-Output "Done. Phone file: .dev-certs/golden-hour-local-ca.crt"
