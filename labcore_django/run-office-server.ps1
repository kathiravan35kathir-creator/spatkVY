# Starts the main system for the office network: staff PCs open http://<this PC>:8000/ in a browser or
# point the SparkVy desktop app at it. Keep this window open while people work. Stop with Ctrl+C.
#   .\run-office-server.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:DJANGO_SETTINGS_MODULE = "config.settings.lan"
$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

# PostgreSQL 17 runs as a Windows service ("postgresql-x64-17") on port 5432 and starts with the PC.
$db = Test-NetConnection 127.0.0.1 -Port 5432 -WarningAction SilentlyContinue
if (-not $db.TcpTestSucceeded) {
    Write-Host "The database is not running. Starting the PostgreSQL service..." -ForegroundColor Yellow
    try { Start-Service postgresql-x64-17 -ErrorAction Stop } catch {
        Write-Host "Could not start it from here. Open the Windows 'Services' app, start 'postgresql-x64-17', then run this again." -ForegroundColor Red
        exit 1
    }
}

& $python manage.py migrate --noinput
& $python manage.py collectstatic --noinput | Out-Null

$ips = Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.PrefixOrigin -in "Dhcp", "Manual" -and $_.IPAddress -notlike "169.254*" -and $_.InterfaceAlias -notlike "vEthernet*" } | Select-Object -ExpandProperty IPAddress
Write-Host ""
Write-Host "SparkVy main system is running. Staff PCs use:" -ForegroundColor Green
foreach ($ip in $ips) { Write-Host "   http://${ip}:8000/" -ForegroundColor Green }
Write-Host "   http://$($env:COMPUTERNAME):8000/" -ForegroundColor Green
Write-Host "Each address must be listed in LAN_HOSTS in .env. Press Ctrl+C to stop."
& (Join-Path $PSScriptRoot ".venv\Scripts\waitress-serve.exe") --listen=0.0.0.0:8000 --threads=8 config.wsgi:application
