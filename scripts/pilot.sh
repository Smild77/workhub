#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

echo "============================================================"
echo "  WorkHub - โหมดทดลองใช้งานในวง LAN (Pilot Launcher)"
echo "============================================================"
echo ""

if ! command -v python3 >/dev/null 2>&1; then
  echo ""
  echo "[X] ยังไม่ได้ติดตั้ง Python 3 บนเครื่องนี้!"
  echo ""
  echo "  วิธีติดตั้ง:"
  echo "  - macOS (Homebrew) : brew install python@3.13"
  echo "  - Ubuntu / Debian  : sudo apt update && sudo apt install -y python3 python3-venv python3-pip"
  exit 1
fi

if ! python3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)"; then
  echo "[X] เวอร์ชัน Python เก่าเกินไป (ต้องการ 3.11 ขึ้นไป แนะนำ 3.13)"
  exit 1
fi

# แพ็กเกจกับพอร์ต: ขาดอะไรจะบอก โชว์คำสั่ง แล้วถามก่อนลง
python3 scripts/check_pc.py --phones

exec .venv/bin/python pilot/pilot_runner.py
