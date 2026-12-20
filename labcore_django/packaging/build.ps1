# Builds the installable SparkVy package: a zip that is extracted on any Windows 10/11 PC and run with SparkVy.exe.
#   powershell -NoProfile -ExecutionPolicy Bypass -File packaging\build.ps1
# Output: packaging\out\SparkVy\ (the folder) and packaging\out\SparkVy-<version>-win-x64.zip  (the main PC),
#         packaging\out\SparkVy-Connect-<version>.zip  (about 1 MB: SparkVy.exe alone, for the other office PCs)
#
# Uses only what is already on this PC (no downloads):
#   - Python runtime the project's .venv was made from, plus the .venv's packages
#   - PostgreSQL 17 from Program Files
#   - Playwright's Chromium headless shell (PDF engine) from %LOCALAPPDATA%\ms-playwright
#   - the C# compiler that ships with Windows (.NET Framework 4.x) for SparkVy.exe
#   - packaging\launcher\webview2: Microsoft's WebView2 SDK files (from nuget.org, kept in the repo) for the app window
# Never packed: .env, databases, uploads, data\, tests, caches, .git.
param(
    [string]$Version = "1.1.0",
    [string]$PgHome = "C:\Program Files\PostgreSQL\17",
    [switch]$NoZip
)
$ErrorActionPreference = "Stop"
$Project = Split-Path $PSScriptRoot -Parent
$OutRoot = Join-Path $PSScriptRoot "out"
$Out = Join-Path $OutRoot "SparkVy"
$Venv = Join-Path $Project ".venv"

function Step($text) { Write-Host "== $text" -ForegroundColor Cyan }
function Copy-Tree($from, $to, [string[]]$xd = @(), [string[]]$xf = @()) {
    $rc = @($from, $to, "/E", "/NFL", "/NDL", "/NJH", "/NJS", "/NP", "/R:1", "/W:1")
    if ($xd.Count) { $rc += "/XD"; $rc += $xd }
    if ($xf.Count) { $rc += "/XF"; $rc += $xf }
    & robocopy @rc | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Copy failed ($LASTEXITCODE): $from -> $to" }
}

# --- inputs ------------------------------------------------------------------------------------------
$cfg = Get-Content (Join-Path $Venv "pyvenv.cfg") | Where-Object { $_ -match "^home\s*=" }
$PyHome = ($cfg -split "=", 2)[1].Trim()
if (-not (Test-Path (Join-Path $PyHome "python.exe"))) { throw "Base Python not found at $PyHome" }
if (-not (Test-Path (Join-Path $PgHome "bin\postgres.exe"))) { throw "PostgreSQL not found at $PgHome" }
$browsers = Join-Path $env:LOCALAPPDATA "ms-playwright"
$pwJson = Get-Content (Join-Path $Venv "Lib\site-packages\playwright\driver\package\browsers.json") -Raw | ConvertFrom-Json
$shellRev = ($pwJson.browsers | Where-Object { $_.name -eq "chromium-headless-shell" }).revision
$shellDir = Join-Path $browsers "chromium_headless_shell-$shellRev"
if (-not (Test-Path $shellDir)) { throw "PDF engine missing: run  .venv\Scripts\python -m playwright install chromium-headless-shell" }
$csc = Join-Path $env:WINDIR "Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$wv = Join-Path $PSScriptRoot "launcher\webview2"
$wvFiles = @("Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll", "WebView2Loader.dll", "LICENSE.txt", "NOTICE.txt")
foreach ($f in $wvFiles) { if (-not (Test-Path (Join-Path $wv $f))) { throw "Missing $wv\$f" } }

# --- clean output (only the build output folder) ------------------------------------------------------
Step "Cleaning $Out"
for ($i = 0; ($i -lt 5) -and (Test-Path $Out); $i++) { cmd /c rmdir /s /q "$Out" 2>$null; if (Test-Path $Out) { Start-Sleep 2 } }
if (Test-Path $Out) { throw "Could not clear $Out (a file is open?)" }
New-Item -ItemType Directory -Force $Out | Out-Null

# --- launcher ------------------------------------------------------------------------------------------
Step "Building SparkVy.exe"
& $csc -nologo -target:winexe -platform:x64 -optimize "-win32icon:$PSScriptRoot\sparkvy.ico" "-out:$Out\SparkVy.exe" `
    -r:System.Windows.Forms.dll -r:System.Drawing.dll -r:System.Net.dll `
    "-r:$wv\Microsoft.Web.WebView2.Core.dll" "-r:$wv\Microsoft.Web.WebView2.WinForms.dll" "$PSScriptRoot\launcher\SparkVy.cs"
if ($LASTEXITCODE -ne 0) { throw "Launcher build failed" }
$wvOut = Join-Path $Out "WebView2"
foreach ($f in $wvFiles) { Copy-Item (Join-Path $wv $f) $Out }
New-Item -ItemType Directory -Force $wvOut | Out-Null
Move-Item (Join-Path $Out "LICENSE.txt") (Join-Path $wvOut "LICENSE.txt"); Move-Item (Join-Path $Out "NOTICE.txt") (Join-Path $wvOut "NOTICE.txt")

# the small package for the other office PCs: the same SparkVy.exe, without the server parts
$connect = Join-Path $OutRoot "SparkVy-Connect"
if (Test-Path $connect) { cmd /c rmdir /s /q "$connect" }
New-Item -ItemType Directory -Force $connect | Out-Null
Copy-Item (Join-Path $Out "SparkVy.exe"), (Join-Path $Out "Microsoft.Web.WebView2.Core.dll"), (Join-Path $Out "Microsoft.Web.WebView2.WinForms.dll"), (Join-Path $Out "WebView2Loader.dll") $connect
Copy-Item $wvOut (Join-Path $connect "WebView2") -Recurse
Copy-Item (Join-Path $PSScriptRoot "README-connect.txt") (Join-Path $connect "README.txt")

# --- app -----------------------------------------------------------------------------------------------
Step "Copying the app"
$app = Join-Path $Out "app"
Copy-Tree $Project $app `
    -xd @(".venv", ".venv-*", (Join-Path $Project "packaging"), (Join-Path $Project "staticfiles"), (Join-Path $Project "media"),
          (Join-Path $Project "private_media"), (Join-Path $Project "data"), (Join-Path $Project "logs"), "__pycache__", ".git", ".pytest_cache", "node_modules", "venv") `
    -xf @(".env", ".env.*", "*.sqlite3", "*.sqlite3-*", "*.log", "tests.py", "tests_*.py", "docker-compose*.yml", "*.ps1", "*.pyc")
Copy-Item (Join-Path $PSScriptRoot "sparkvy_service.py") $app
Copy-Item (Join-Path $PSScriptRoot "README.txt") $Out

# --- Python ----------------------------------------------------------------------------------------------
Step "Copying Python from $PyHome"
$py = Join-Path $Out "runtime\python"
Copy-Tree $PyHome $py -xd @((Join-Path $PyHome "Lib\site-packages"), (Join-Path $PyHome "Lib\test"), (Join-Path $PyHome "Lib\idlelib"),
                           (Join-Path $PyHome "Lib\tkinter"), (Join-Path $PyHome "Lib\turtledemo"), (Join-Path $PyHome "tcl"),
                           (Join-Path $PyHome "Scripts"), (Join-Path $PyHome "include"), (Join-Path $PyHome "libs"), (Join-Path $PyHome "Doc"), "__pycache__") `
                      -xf @("_tkinter.pyd", "tcl*.dll", "tk*.dll", "*.pyc")
# boto3/botocore/s3transfer are only for cloud (S3) storage, never used by the installed copy (about 30 MB)
Copy-Tree (Join-Path $Venv "Lib\site-packages") (Join-Path $py "Lib\site-packages") -xd @("__pycache__", "pip", "boto3", "botocore", "s3transfer", "boto3-*", "botocore-*", "s3transfer-*") -xf @("*.pyc")

# --- PostgreSQL ------------------------------------------------------------------------------------------
Step "Copying PostgreSQL from $PgHome"
$pg = Join-Path $Out "runtime\pgsql"
Copy-Tree (Join-Path $PgHome "bin") (Join-Path $pg "bin") -xf @("stackbuilder.exe", "wx*.dll", "ecpg.exe", "pgbench.exe", "test_*.exe", "testplug.dll", "*.lib", "*.pdb")
Copy-Tree (Join-Path $PgHome "lib") (Join-Path $pg "lib") -xf @("*.lib", "*.a", "*.pdb")
Copy-Tree (Join-Path $PgHome "share") (Join-Path $pg "share") -xd @((Join-Path $PgHome "share\doc"))
foreach ($dll in "vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "concrt140.dll") {
    $src = Join-Path $env:WINDIR "System32\$dll"
    if (Test-Path $src) { Copy-Item $src (Join-Path $pg "bin") -Force }  # a clean PC may not have the VC++ runtime
}
foreach ($lic in "server_license.txt", "commandlinetools_3rd_party_licenses.txt") {
    if (Test-Path (Join-Path $PgHome $lic)) { Copy-Item (Join-Path $PgHome $lic) $pg }
}

# --- PDF engine ------------------------------------------------------------------------------------------
Step "Copying the PDF engine (chromium_headless_shell-$shellRev)"
Copy-Tree $shellDir (Join-Path $Out "runtime\browsers\chromium_headless_shell-$shellRev")

# --- static files and byte-code, built once here instead of on every start ---------------------------------
Step "Collecting static files"
$scratch = Join-Path $OutRoot "build-data"
New-Item -ItemType Directory -Force $scratch | Out-Null
$env:DJANGO_SETTINGS_MODULE = "config.settings.desktop"
$env:SPARKVY_DATA = $scratch
$env:SECRET_KEY = "build-only-not-used-at-runtime"
& (Join-Path $py "python.exe") -E -s (Join-Path $app "manage.py") collectstatic --noinput -v 0
if ($LASTEXITCODE -ne 0) { throw "collectstatic failed" }
Remove-Item Env:DJANGO_SETTINGS_MODULE, Env:SPARKVY_DATA, Env:SECRET_KEY
Remove-Item $scratch -Recurse -Force
Step "Pre-compiling Python files"
& (Join-Path $py "python.exe") -E -s -m compileall -q -j 0 $app (Join-Path $py "Lib") | Out-Null

# --- checks: nothing secret or personal in the package ------------------------------------------------
Step "Checking the package"
$bad = @(Get-ChildItem $Out -Recurse -Force -File | Where-Object { ($_.Name -eq ".env") -or ($_.Name -like "*.sqlite3") -or ($_.Name -like "*.dump") })
if (Test-Path (Join-Path $Out "data")) { $bad += Get-Item (Join-Path $Out "data") }
if ($bad.Count) { $bad | ForEach-Object { Write-Host "  not allowed: $($_.FullName)" -ForegroundColor Red }; throw "Package contains files it must not" }
$size = (Get-ChildItem $Out -Recurse -File | Measure-Object Length -Sum).Sum / 1MB
Write-Host ("   folder size: {0:N0} MB" -f $size)

if (-not $NoZip) {
    Step "Zipping"
    $zip = Join-Path $OutRoot "SparkVy-$Version-win-x64.zip"
    if (Test-Path $zip) { Remove-Item $zip -Force }
    Push-Location $OutRoot
    & "$env:WINDIR\System32\tar.exe" -a -c -f $zip "SparkVy"
    Pop-Location
    if ($LASTEXITCODE -ne 0) { throw "Zip failed" }
    Write-Host ("   {0} ({1:N0} MB)" -f $zip, ((Get-Item $zip).Length / 1MB)) -ForegroundColor Green
    $czip = Join-Path $OutRoot "SparkVy-Connect-$Version.zip"
    if (Test-Path $czip) { Remove-Item $czip -Force }
    Push-Location $OutRoot
    & "$env:WINDIR\System32\tar.exe" -a -c -f $czip "SparkVy-Connect"
    Pop-Location
    if ($LASTEXITCODE -ne 0) { throw "Connect zip failed" }
    Write-Host ("   {0} ({1:N1} MB)" -f $czip, ((Get-Item $czip).Length / 1MB)) -ForegroundColor Green
}
Write-Host "Done." -ForegroundColor Green
