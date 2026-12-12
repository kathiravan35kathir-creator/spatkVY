# Builds a self-contained Windows x64 copy of the desktop app and zips it.
# Testers unzip and run SparkVy.exe: no .NET install needed.
#   ./scripts/publish.ps1 -Version 0.1.0 [-Server https://admin.sparkvy.example/]
# The installer with auto-update (Velopack) and code signing come in Phase 1 sign-off; see docs/DESKTOP.md.
param(
    [string]$Version = "0.1.0",
    [string]$Server = ""
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$out = "publish/SparkVy-$Version-win-x64"
if (Test-Path $out) { Remove-Item $out -Recurse -Force }
dotnet publish src/SparkVy.Desktop -c Release -r win-x64 --self-contained true -p:Version=$Version `
    -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true -o $out
if ($Server) {
    $settings = Join-Path $out "appsettings.json"
    $json = Get-Content $settings -Raw | ConvertFrom-Json
    $json.ServerUrl = $Server
    $json | ConvertTo-Json | Set-Content $settings -Encoding utf8
}
Compress-Archive -Path "$out/*" -DestinationPath "publish/SparkVy-$Version-win-x64.zip" -Force
Write-Host "Packaged publish/SparkVy-$Version-win-x64.zip"
