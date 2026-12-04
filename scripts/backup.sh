#!/bin/sh
# Backup do banco e das planilhas importadas. Uso: sh scripts/backup.sh [dias_a_manter]
set -eu
cd "$(dirname "$0")/.."
DIAS="${1:-30}"
NOME="inventario-$(date +%Y%m%d-%H%M%S).dump"

docker compose exec -T db sh -c "pg_dump -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -Fc -f /backups/$NOME.parcial && mv /backups/$NOME.parcial /backups/$NOME"
docker compose cp web:/app/arquivos/. backups/arquivos
docker compose exec -T db sh -c "find /backups -maxdepth 1 -name 'inventario-*.dump' -mtime +$DIAS -delete"
echo "Backup gravado em backups/$NOME"
