param(
  [string]$DatabaseUrl = $env:DATABASE_URL,
  [Parameter(Mandatory=$true)][string]$InputFile
)
if (-not $DatabaseUrl) { throw "DATABASE_URL nao definido." }
if (-not (Test-Path $InputFile)) { throw "Ficheiro nao encontrado: $InputFile" }
Write-Host "A restaurar $InputFile"
pg_restore --clean --if-exists --no-owner --dbname="$DatabaseUrl" "$InputFile"
if ($LASTEXITCODE -ne 0) { throw "pg_restore falhou." }
Write-Host "Restauro concluido."
