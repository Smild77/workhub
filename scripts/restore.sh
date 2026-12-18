#!/usr/bin/env bash
# Restore from files made by backup.sh. THIS REPLACES the current data.
#
#   ./scripts/restore.sh backups/db-20261217-2330.sql.gz backups/media-20261217-2330.tar.gz
#
# The media file is optional (database only if you leave it out).
set -euo pipefail
# Git Bash on Windows: don't rewrite /app/... paths passed to docker.
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")/.."

db_file="${1:?ระบุไฟล์ db-*.sql.gz}"
media_file="${2:-}"

echo "กำลังกู้ฐานข้อมูลจาก $db_file (ข้อมูลปัจจุบันจะถูกแทนที่)"
gunzip -c "$db_file" | docker compose exec -T db psql -U workhub -d workhub -q -v ON_ERROR_STOP=1

if [ -n "$media_file" ]; then
  echo "กำลังกู้ไฟล์แนบจาก $media_file"
  docker compose exec -T web sh -c 'tar xzf - -C /app/media' < "$media_file"
fi

docker compose restart web scheduler
echo "กู้ข้อมูลเสร็จแล้ว"
