#!/usr/bin/env sh
set -eu
: "${DATABASE_URL:?DATABASE_URL nao definido}"
OUT_DIR="${1:-backups}"
mkdir -p "$OUT_DIR"
FILE="$OUT_DIR/umclique-$(date +%Y%m%d-%H%M%S).dump"
echo "A criar backup em $FILE"
pg_dump --format=custom --dbname="$DATABASE_URL" --file="$FILE"
echo "Backup concluido: $FILE"
