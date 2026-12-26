# Opens TCP 8000 (http) and 8443 (https) for phones on the same local network only.
# - Private network profile only: the rule does nothing on a Public Wi-Fi network.
# - LocalSubnet only: other internet addresses cannot reach it.
# - Does not disable Windows Firewall. Remove the rule with -Remove.
# Must be run in an elevated PowerShell (Run as administrator).
#   powershell -ExecutionPolicy Bypass -File scripts/open-lan-firewall.ps1
#   powershell -ExecutionPolicy Bypass -File scripts/open-lan-firewall.ps1 -Remove
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$name = 'Golden Hour LAN (private network only)'

$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  throw 'Run this script from an elevated PowerShell (Run as administrator).'
}

Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue | Remove-NetFirewallRule
if ($Remove) { Write-Output 'Golden Hour LAN firewall rule removed.'; exit 0 }

New-NetFirewallRule -DisplayName $name -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8000,8443 `
  -Profile Private -RemoteAddress LocalSubnet -Description 'Golden Hour dev site for phones on the same private Wi-Fi.' | Out-Null
Get-NetFirewallRule -DisplayName $name | Get-NetFirewallPortFilter | Select-Object Protocol,LocalPort | Format-Table -AutoSize | Out-String | Write-Output
Get-NetFirewallRule -DisplayName $name | Select-Object DisplayName,Enabled,Direction,Action,Profile | Format-Table -AutoSize | Out-String | Write-Output
