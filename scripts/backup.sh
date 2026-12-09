#!/bin/sh
# Dump the database without locking tables and archive the uploads volume.
set -eu
stamp=$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p backups
docker compose exec -T mysql sh -c 'exec mysqldump --single-transaction --no-tablespaces -unovaledger -p"$MYSQL_PASSWORD" novaledger' > "backups/novaledger-${stamp}.sql"
volume=$(docker compose config --format json | python3 -c 'import json,sys; print([v for k,v in json.load(sys.stdin)["volumes"].items() if "warehouse-data" in k][0].get("name", "warehouse-data"))' 2>/dev/null || true)
if [ -z "${volume}" ]; then
  volume="$(basename "$(pwd)")_warehouse-data"
fi
docker run --rm -v "${volume}:/data:ro" -v "$PWD/backups:/backup" alpine tar -C /data -czf "/backup/uploads-${stamp}.tgz" .
echo "Wrote backups/novaledger-${stamp}.sql and backups/uploads-${stamp}.tgz"
