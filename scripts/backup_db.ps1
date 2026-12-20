param(
  [string]$DatabaseUrl = $env:DATABASE_URL,
  [string]$OutputDir = "backups"
)
if (-not $DatabaseUrl) { throw "DATABASE_URL nao definido." }
New-Item -ItemType Directory -Force $OutputDir | Out-Null
$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$file = Join-Path $OutputDir "umclique-$timestamp.dump"
Write-Host "A criar backup em $file"
pg_dump --format=custom --dbname="$DatabaseUrl" --file="$file"
if ($LASTEXITCODE -ne 0) { throw "pg_dump falhou." }
Write-Host "Backup concluido: $file"
