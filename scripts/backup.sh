#!/usr/bin/env bash
# Back up the database and all uploaded files into ./backups
# Keeps the newest 14 of each. Safe to run while people are using the system.
#
#   ./scripts/backup.sh
#
# ./scripts/start.sh installs the nightly cron entry (23:30) by itself; to do it by hand:
#   30 23 * * * cd /path/to/workhub && ./scripts/backup.sh >> backups/backup.log 2>&1
# The health page (staff) warns if the newest db-*.sql.gz is older than 36 hours.
# Then copy the backups folder to another machine/NAS now and then.
set -euo pipefail
# Git Bash on Windows: don't rewrite /app/... paths passed to docker.
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")/.."
mkdir -p backups
stamp="$(date +%Y%m%d-%H%M)"

# Write to .part files and rename only when the command succeeded, so a failed run
# never leaves a truncated file that looks like a good backup.
trap 'rm -f backups/*.part' EXIT
docker compose exec -T db pg_dump -U workhub -d workhub --clean --if-exists | gzip > "backups/db-$stamp.sql.gz.part"
docker compose exec -T web tar czf - -C /app/media . > "backups/media-$stamp.tar.gz.part"
mv "backups/db-$stamp.sql.gz.part" "backups/db-$stamp.sql.gz"
mv "backups/media-$stamp.tar.gz.part" "backups/media-$stamp.tar.gz"

for pattern in "db-*.sql.gz" "media-*.tar.gz"; do
  # shellcheck disable=SC2012
  ls -1t backups/$pattern 2>/dev/null | tail -n +15 | while read -r old; do rm -f "$old"; done
done

echo "สำรองข้อมูลแล้ว: backups/db-$stamp.sql.gz, backups/media-$stamp.tar.gz"
