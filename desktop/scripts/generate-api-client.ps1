# Regenerates the C# API client from docs/openapi.yaml.
# Run after the server's API changes:
#   cd labcore_django; python manage.py spectacular --file ../docs/openapi.yaml --validate
#   cd ../desktop; ./scripts/generate-api-client.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
dotnet tool restore | Out-Null
dotnet nswag run nswag.json
$file = "src/SparkVy.ApiClient/Generated/SparkVyApi.g.cs"
$text = [IO.File]::ReadAllText($file)
# .NET 8's JsonStringEnumConverter ignores [EnumMember]; ours honours it ("in_testing", "01").
$text = $text.Replace("typeof(System.Text.Json.Serialization.JsonStringEnumConverter)", "typeof(SparkVy.ApiClient.EnumMemberConverter)")
[IO.File]::WriteAllText($file, $text, (New-Object Text.UTF8Encoding $false))
Write-Host "API client regenerated."
