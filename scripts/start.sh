#!/usr/bin/env bash
# Start WorkHub with Docker in one go. No questions asked.
#
#   ./scripts/start.sh          start (or update) the real system
#   ./scripts/start.sh --demo   same, plus demo users/machines/tickets to try it out
#
# First run creates .env with random passwords. Run it again after `git pull`
# to rebuild and restart with the new version; your data stays.
set -euo pipefail
# Git Bash on Windows: don't rewrite /app/... paths passed to docker.
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")/.."

rand() { head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n'; }

if [ ! -f .env ]; then
  ipv4='^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$'
  ip="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
  if ! [[ "$ip" =~ $ipv4 ]]; then
    # Windows (Git Bash): first IPv4 address from ipconfig
    ip="$(ipconfig 2>/dev/null | grep -a 'IPv4' | head -1 | sed -E 's/.*: *([0-9.]+).*/\1/' | tr -d '\r' || true)"
  fi
  [[ "$ip" =~ $ipv4 ]] || ip=""
  hosts="localhost,127.0.0.1${ip:+,$ip}"
  admin_pw="$(rand | cut -c1-12)"
  sed -e "s|^DJANGO_SECRET_KEY=.*|DJANGO_SECRET_KEY=$(rand)$(rand)|" \
      -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(rand)|" \
      -e "s|^DJANGO_ALLOWED_HOSTS=.*|DJANGO_ALLOWED_HOSTS=$hosts|" \
      -e "s|^DJANGO_CSRF_TRUSTED_ORIGINS=.*|DJANGO_CSRF_TRUSTED_ORIGINS=|" \
      -e "s|^DJANGO_SUPERUSER_PASSWORD=.*|DJANGO_SUPERUSER_PASSWORD=$admin_pw|" \
      .env.example > .env
  echo "สร้างไฟล์ .env แล้ว — รหัสผ่าน admin: $admin_pw (เก็บไว้ใน .env ด้วย)"
  echo "เปิดเว็บได้จาก: $hosts (เพิ่ม IP อื่นได้ที่ DJANGO_ALLOWED_HOSTS ใน .env)"
fi

docker compose up -d --build

echo "รอเว็บพร้อม..."
ready=0
for _ in $(seq 1 60); do
  if docker compose exec -T web python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/login/')" >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 2
done
if [ "$ready" != "1" ]; then
  echo "เว็บยังไม่ขึ้น ดู log ด้วย: docker compose logs web --tail 50"
  exit 1
fi

if [ "${1:-}" = "--demo" ]; then
  docker compose exec -T web python manage.py seed_demo
fi

port="$(grep -E '^WORKHUB_PORT=' .env | cut -d= -f2 || true)"
port="${port:-8000}"
echo
echo "พร้อมใช้งาน: http://localhost:$port"
echo "จากมือถือ/เครื่องอื่นในวงแลน: http://<IP ของเครื่องนี้>:$port (IP ต้องอยู่ใน DJANGO_ALLOWED_HOSTS ใน .env)"
echo "ผู้ดูแลระบบ: $(grep -E '^DJANGO_SUPERUSER_USERNAME=' .env | cut -d= -f2) / รหัสผ่านดูใน .env (DJANGO_SUPERUSER_PASSWORD)"
