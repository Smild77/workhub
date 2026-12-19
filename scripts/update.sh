#!/usr/bin/env bash
# Update the server to the newest version. No questions asked. Your data stays.
#
#   ./scripts/update.sh
#
# Pulls the code, rebuilds, restarts, waits until the site answers.
# (Back up first if you are nervous: ./scripts/backup.sh)
set -euo pipefail
# Git Bash on Windows: don't rewrite /app/... paths passed to docker.
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")/.."

git pull --ff-only

# The release number is in VERSION; the git commit is shown next to it on the health page.
WORKHUB_BUILD="$(git rev-parse --short HEAD)"
export WORKHUB_BUILD

mkdir -p backups
docker compose up -d --build

echo "รอเว็บพร้อม..."
ready=0
for _ in $(seq 1 60); do
  if docker compose exec -T web python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health/live')" >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 2
done
if [ "$ready" != "1" ]; then
  echo "เว็บยังไม่ขึ้น ดู log ด้วย: docker compose logs web --tail 50"
  exit 1
fi

echo "อัปเดตเสร็จแล้ว เวอร์ชัน $(cat VERSION) · $WORKHUB_BUILD"
