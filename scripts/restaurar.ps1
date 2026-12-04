# Restaura um backup de .\backups. Uso: .\scripts\restaurar.ps1 inventario-AAAAMMDD-HHMMSS.dump
param([Parameter(Mandatory = $true)][string]$Arquivo)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
$Arquivo = Split-Path $Arquivo -Leaf
if (-not (Test-Path "backups\$Arquivo")) { throw "backups\$Arquivo nao existe" }
if ((Read-Host "O banco atual sera SUBSTITUIDO por $Arquivo. Digite SIM para continuar") -cne "SIM") { Write-Output "Cancelado."; exit 1 }

docker compose stop web monitor
# Restaura num banco temporario e so troca se tudo der certo.
$comandos = "set -e; dropdb -U `$POSTGRES_USER --if-exists restauracao; createdb -U `$POSTGRES_USER restauracao; " +
    "pg_restore -U `$POSTGRES_USER -d restauracao --exit-on-error /backups/$Arquivo; " +
    "dropdb -U `$POSTGRES_USER --force `$POSTGRES_DB; " +
    "echo ALTER DATABASE restauracao RENAME TO `$POSTGRES_DB | psql -U `$POSTGRES_USER -d postgres -v ON_ERROR_STOP=1"
docker compose exec -T db sh -c $comandos
$ok = $LASTEXITCODE -eq 0
docker compose up -d
if (-not $ok) { throw "A restauracao falhou; confira as mensagens acima." }
Write-Output "Restauracao concluida."
