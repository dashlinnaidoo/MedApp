# Points the phone app at this computer's current Wi-Fi address.
# Home and office routers often hand out a new address, and the phone app then
# can't reach the API ("Failed to connect to 192.168.x.x:8000"). start-all.bat
# runs this every time, so mobile\.env always has the right address.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $root "mobile\.env"

$ip = (Get-NetIPConfiguration |
    Where-Object { $_.IPv4DefaultGateway -ne $null -and $_.NetAdapter.Status -eq "Up" } |
    Select-Object -First 1).IPv4Address.IPAddress
if (-not $ip) { Write-Host "Couldn't find this computer's Wi-Fi address. mobile\.env left as it is."; exit 0 }

$lines = @()
if (Test-Path $envFile) { $lines = Get-Content $envFile }
$set = @{ "EXPO_PUBLIC_API_URL" = "http://${ip}:8000"; "EXPO_PUBLIC_WEB_URL" = "http://${ip}:3000" }
foreach ($key in $set.Keys) {
    $line = "$key=$($set[$key])"
    if ($lines -match "^$key=") { $lines = $lines -replace "^$key=.*", $line } else { $lines += $line }
}
if (-not ($lines -match "^EXPO_PUBLIC_PRACTICE_ID=")) { $lines += "EXPO_PUBLIC_PRACTICE_ID=00000000-0000-4000-8000-000000000001" }
Set-Content -Path $envFile -Value $lines -Encoding ascii
Write-Host "Phone app will use the API at http://${ip}:8000"
