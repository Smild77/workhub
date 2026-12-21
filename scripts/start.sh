#!/usr/bin/env bash
# Start WorkHub with Docker in one go. No questions asked.
#
#   ./scripts/start.sh          start (or update) the real system
#   ./scripts/start.sh --demo   same, plus demo users/machines/tickets to try it out
#
# First run creates .env with random passwords and the HTTPS certificates
# (deploy/certs). To update to a new version later use ./scripts/update.sh.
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

# Read one value from .env (empty if missing)
env_get() { grep -E "^$1=" .env | head -1 | cut -d= -f2- | tr -d '\r' || true; }

# HTTPS certificates: made once. Hosts/IPs come from DJANGO_ALLOWED_HOSTS.
if [ ! -f deploy/certs/server.crt ] || [ ! -f deploy/certs/server.key ]; then
  bash scripts/make-certs.sh "$(env_get DJANGO_ALLOWED_HOSTS)"
fi

mkdir -p backups   # mounted read-only into the containers (health page checks the last backup)

# Nightly backup at 23:30 via cron. Idempotent: the marker comment identifies our line
# (one per install folder), so running start.sh again never adds a duplicate.
install_backup_cron() {
  local marker="# workhub-nightly-backup $PWD"
  if ! command -v crontab >/dev/null 2>&1; then
    echo "ไม่พบคำสั่ง crontab — ยังไม่ได้ตั้งสำรองข้อมูลอัตโนมัติ (ตั้งเองหรือรัน ./scripts/backup.sh เป็นระยะ)"
    return 0
  fi
  local current
  current="$(crontab -l 2>/dev/null || true)"
  if printf '%s\n' "$current" | grep -qF -- "$marker"; then
    echo "ตั้งสำรองข้อมูลอัตโนมัติไว้แล้ว (cron 23:30 ทุกคืน) — ไม่เพิ่มซ้ำ"
    return 0
  fi
  local line="30 23 * * * cd '$PWD' && ./scripts/backup.sh >> backups/backup.log 2>&1 $marker"
  if { printf '%s\n' "$current" | sed '/^$/d'; printf '%s\n' "$line"; } | crontab - 2>/dev/null; then
    echo "ตั้งสำรองข้อมูลอัตโนมัติแล้ว: ทุกคืน 23:30 → backups/ (ดูด้วย crontab -l)"
  else
    echo "ตั้ง cron ไม่สำเร็จ — ยังไม่มีการสำรองอัตโนมัติ ให้รัน ./scripts/backup.sh เป็นระยะ"
  fi
}
install_backup_cron

# The release number is in VERSION; the git commit is shown next to it on the health page.
WORKHUB_BUILD="$(git rev-parse --short HEAD 2>/dev/null || echo dev)"
export WORKHUB_BUILD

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

if [ "${1:-}" = "--demo" ]; then
  # Adds demo accounts that all share the password demo1234 (admin included) and sample data.
  # Not --reset: nothing existing is deleted. (seed_demo --reset refuses to run here without --i-know.)
  echo "คำเตือน: --demo สร้างบัญชีตัวอย่าง (admin และอื่นๆ) ที่ใช้รหัสผ่าน demo1234 ใช้ทดลองเท่านั้น ห้ามใช้กับข้อมูลจริง — ลบบัญชีเหล่านี้หรือเปลี่ยนรหัสผ่านก่อนใช้งานจริง"
  docker compose exec -T web python manage.py seed_demo
fi

https_port="$(env_get WORKHUB_HTTPS_PORT)"
https_port="${https_port:-443}"
suffix=""
[ "$https_port" = "443" ] || suffix=":$https_port"
echo
echo "พร้อมใช้งาน (เวอร์ชัน $(cat VERSION) · $WORKHUB_BUILD)"
for h in $(env_get DJANGO_ALLOWED_HOSTS | tr ',' ' '); do
  echo "  https://$h$suffix"
done
echo "ครั้งแรกเบราว์เซอร์จะเตือนว่าไม่ปลอดภัย จนกว่าจะติดตั้ง deploy/certs/ca.crt บนเครื่องนั้น (วิธีทำดู deploy/certs/README.md)"
echo "ผู้ดูแลระบบ: $(env_get DJANGO_SUPERUSER_USERNAME) / รหัสผ่านดูใน .env (DJANGO_SUPERUSER_PASSWORD)"
