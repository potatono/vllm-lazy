#Requires -RunAsAdministrator
<#
.SYNOPSIS
    Configures a Windows port proxy and firewall rule to expose the WSL2
    vLLM service on the LAN. Run as Administrator. Re-run after each
    Windows restart (the WSL2 internal IP changes on every boot).

.PARAMETER Port
    The port to forward (default: 8556).

.PARAMETER FirewallRuleName
    Display name for the Windows Firewall inbound rule.

.EXAMPLE
    .\setup-portproxy.ps1
    .\setup-portproxy.ps1 -Port 8556
#>
param(
    [int]$Port = 8556,
    [string]$FirewallRuleName = "WSL2 vLLM Service"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# Resolve current WSL2 IP
$wslIp = (wsl -- hostname -I).Trim().Split(" ")[0]
if (-not $wslIp) {
    Write-Error "Could not determine WSL2 IP address. Is WSL2 running?"
    exit 1
}
Write-Host "WSL2 IP: $wslIp" -ForegroundColor Cyan

# Remove existing portproxy rule for this port (idempotent)
$existing = netsh interface portproxy show v4tov4 | Select-String "0\.0\.0\.0\s+$Port\s"
if ($existing) {
    Write-Host "Removing existing portproxy rule for port $Port..."
    netsh interface portproxy delete v4tov4 listenport=$Port listenaddress=0.0.0.0 | Out-Null
}

# Add new portproxy rule
Write-Host "Adding portproxy: 0.0.0.0:$Port -> ${wslIp}:$Port"
netsh interface portproxy add v4tov4 `
    listenport=$Port `
    listenaddress=0.0.0.0 `
    connectport=$Port `
    connectaddress=$wslIp

# Firewall rule (idempotent)
$existingRule = Get-NetFirewallRule -DisplayName $FirewallRuleName -ErrorAction SilentlyContinue
if ($existingRule) {
    Write-Host "Updating existing firewall rule '$FirewallRuleName'..."
    Set-NetFirewallRule -DisplayName $FirewallRuleName -LocalPort $Port
} else {
    Write-Host "Creating firewall inbound rule '$FirewallRuleName'..."
    New-NetFirewallRule `
        -DisplayName $FirewallRuleName `
        -Direction Inbound `
        -Protocol TCP `
        -LocalPort $Port `
        -Action Allow `
        -Profile Any | Out-Null
}

Write-Host ""
Write-Host "Done. Port $Port on all Windows interfaces now forwards to WSL2 ($wslIp)." -ForegroundColor Green
Write-Host "Re-run this script after each Windows restart." -ForegroundColor Yellow
