# Shares the SparkVy staff site on the internet through ngrok, for people outside the office.
# The office server (run-office-server.ps1, port 8000) keeps running as before; this one uses port 8002.
#   .\run-share-server.ps1
# Needs: Docker Desktop running (database) and ngrok signed in (ngrok config add-authtoken ...). Stop with Ctrl+C.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$port = 8002

$db = Test-NetConnection 127.0.0.1 -Port 5433 -WarningAction SilentlyContinue
if (-not $db.TcpTestSucceeded) {
    Write-Host "Starting the database (Docker Desktop must be running)..."
    docker compose -f docker-compose.dev.yml up -d
}

# Start the tunnel first, so we know the public address before Django starts.
$ngrok = Start-Process ngrok -ArgumentList "http", "$port", "--log", "stdout" -PassThru -WindowStyle Hidden
$url = $null
for ($i = 0; $i -lt 30 -and -not $url; $i++) {
    Start-Sleep -Seconds 1
    try { $url = ((Invoke-RestMethod http://127.0.0.1:4040/api/tunnels).tunnels | Where-Object { $_.public_url -like "https://*" } | Select-Object -First 1).public_url } catch { }
}
if (-not $url) { Stop-Process -Id $ngrok.Id -ErrorAction SilentlyContinue; throw "ngrok did not start. Run: ngrok config check" }

$env:DJANGO_SETTINGS_MODULE = "config.settings.share"
$env:SHARE_HOST = ([Uri]$url).Host
& $python manage.py collectstatic --noinput | Out-Null

Write-Host ""
Write-Host "SparkVy is shared at:  $url" -ForegroundColor Green
Write-Host "Anyone with this link sees the login page. Press Ctrl+C to stop sharing."
try {
    & (Join-Path $PSScriptRoot ".venv\Scripts\waitress-serve.exe") --listen=127.0.0.1:$port --threads=8 --url-scheme=https config.wsgi:application
} finally {
    Stop-Process -Id $ngrok.Id -ErrorAction SilentlyContinue
}
