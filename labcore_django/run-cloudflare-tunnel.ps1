# Shares the SparkVy staff site on the internet through a Cloudflare quick tunnel (free, no domain needed).
# The office server (run-office-server.ps1, port 8000) keeps running as before; this one uses port 8002.
#   .\run-cloudflare-tunnel.ps1
# The link (https://<random>.trycloudflare.com) changes every time this starts. Stop with Ctrl+C.
# Needs: the PostgreSQL service running (database) and cloudflared installed (winget install Cloudflare.cloudflared).
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$port = 8002
$cloudflared = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
if (-not $cloudflared) { $cloudflared = "C:\Program Files (x86)\cloudflared\cloudflared.exe" }

# PostgreSQL 17 runs as a Windows service ("postgresql-x64-17") on port 5432 and starts with the PC.
$db = Test-NetConnection 127.0.0.1 -Port 5432 -WarningAction SilentlyContinue
if (-not $db.TcpTestSucceeded) {
    Write-Host "The database is not running. Starting the PostgreSQL service..." -ForegroundColor Yellow
    try { Start-Service postgresql-x64-17 -ErrorAction Stop } catch {
        Write-Host "Could not start it from here. Open the Windows 'Services' app, start 'postgresql-x64-17', then run this again." -ForegroundColor Red
        exit 1
    }
}

# Start the tunnel first and read its public address from the log.
$log = Join-Path $env:TEMP "sparkvy-cloudflared.log"
Remove-Item $log -ErrorAction SilentlyContinue
# IPv4 only: this network has no working IPv6 route to Cloudflare's edge, which made the first connection time out.
$tunnel = Start-Process $cloudflared -ArgumentList "tunnel", "--no-autoupdate", "--edge-ip-version", "4", "--url", "http://127.0.0.1:$port" -RedirectStandardError $log -PassThru -WindowStyle Hidden
$url = $null
for ($i = 0; $i -lt 120 -and -not $url; $i++) {
    Start-Sleep -Seconds 1
    if (Test-Path $log) { $url = (Select-String -Path $log -Pattern "https://[a-z0-9-]+\.trycloudflare\.com" | Select-Object -First 1).Matches.Value }
}
if (-not $url) { Stop-Process -Id $tunnel.Id -ErrorAction SilentlyContinue; throw "The Cloudflare tunnel did not start. See $log" }

$env:DJANGO_SETTINGS_MODULE = "config.settings.share"
$env:SHARE_HOST = ([Uri]$url).Host
& $python manage.py collectstatic --noinput | Out-Null

Write-Host ""
Write-Host "SparkVy is shared at:  $url" -ForegroundColor Green
Write-Host "Anyone with this link sees the login page. Press Ctrl+C to stop sharing."
try {
    & (Join-Path $PSScriptRoot ".venv\Scripts\waitress-serve.exe") --listen=127.0.0.1:$port --threads=8 --url-scheme=https config.wsgi:application
} finally {
    Stop-Process -Id $tunnel.Id -ErrorAction SilentlyContinue
}
