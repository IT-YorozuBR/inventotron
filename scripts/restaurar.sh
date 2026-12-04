#!/bin/sh
# Restaura um backup de ./backups. Uso: sh scripts/restaurar.sh inventario-AAAAMMDD-HHMMSS.dump
set -eu
cd "$(dirname "$0")/.."
ARQUIVO="$(basename "${1:?informe o nome do arquivo em ./backups}")"
[ -f "backups/$ARQUIVO" ] || { echo "backups/$ARQUIVO não existe"; exit 1; }
printf 'O banco atual será SUBSTITUÍDO por %s. Digite SIM para continuar: ' "$ARQUIVO"
read -r RESPOSTA
[ "$RESPOSTA" = "SIM" ] || { echo "Cancelado."; exit 1; }

docker compose stop web monitor
# Restaura num banco temporário e só troca se tudo der certo.
docker compose exec -T db sh -c "
  set -e
  dropdb -U \"\$POSTGRES_USER\" --if-exists restauracao
  createdb -U \"\$POSTGRES_USER\" restauracao
  pg_restore -U \"\$POSTGRES_USER\" -d restauracao --exit-on-error /backups/$ARQUIVO
  dropdb -U \"\$POSTGRES_USER\" --force \"\$POSTGRES_DB\"
  psql -U \"\$POSTGRES_USER\" -d postgres -v ON_ERROR_STOP=1 -c \"ALTER DATABASE restauracao RENAME TO \$POSTGRES_DB\"
"
docker compose up -d
echo "Restauração concluída."
