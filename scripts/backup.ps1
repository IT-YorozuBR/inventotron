# Backup do banco e das planilhas importadas. Uso: .\scripts\backup.ps1 [-Dias 30]
param([int]$Dias = 30)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
$nome = "inventario-{0:yyyyMMdd-HHmmss}.dump" -f (Get-Date)

# O arquivo e gravado dentro do container (pasta ./backups) para nao corromper o binario.
docker compose exec -T db sh -c "pg_dump -U `$POSTGRES_USER -d `$POSTGRES_DB -Fc -f /backups/$nome.parcial && mv /backups/$nome.parcial /backups/$nome"
if ($LASTEXITCODE -ne 0) { throw "pg_dump falhou" }
docker compose cp web:/app/arquivos/. backups/arquivos
if ($LASTEXITCODE -ne 0) { throw "copia das planilhas falhou" }
docker compose exec -T db find /backups -maxdepth 1 -name "inventario-*.dump" -mtime +$Dias -delete
Write-Output "Backup gravado em backups\$nome"
