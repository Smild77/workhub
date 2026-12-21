#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

echo "============================================================"
echo "  WorkHub - โหมดทดลองใช้งานในวง LAN (Pilot Launcher)"
echo "============================================================"
echo ""

echo "[1/4] กำลังตรวจสอบ Python บนเครื่อง..."
if ! command -v python3 >/dev/null 2>&1; then
  echo ""
  echo "[X] ยังไม่ได้ติดตั้ง Python 3 บนเครื่องนี้!"
  echo ""
  echo "  วิธีติดตั้ง:"
  echo "  - macOS (Homebrew) : brew install python@3.13"
  echo "  - Ubuntu / Debian  : sudo apt update && sudo apt install -y python3 python3-venv python3-pip"
  exit 1
fi

if ! python3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"; then
  echo "[X] เวอร์ชัน Python เก่าเกินไป (ต้องการ 3.10 ขึ้นไป แนะนำ 3.13)"
  exit 1
fi
echo "    -> พบ $(python3 --version)"

echo ""
echo "[2/4] กำลังเตรียม Virtual Environment (.venv)..."
if [ ! -x ".venv/bin/python" ]; then
  if ! python3 -m venv .venv; then
    echo "[X] สร้าง .venv ไม่สำเร็จ (บน Ubuntu/Debian ให้ลงเพิ่ม: sudo apt install -y python3-venv)"
    exit 1
  fi
fi

echo ""
echo "[3/4] กำลังตรวจสอบและติดตั้งแพ็กเกจ (ครั้งแรกใช้เวลาประมาณ 1 นาที)..."
.venv/bin/python -m pip install -q --disable-pip-version-check -r requirements-local.txt

echo ""
echo "[4/4] กำลังตั้งค่าระบบและเปิดเซิร์ฟเวอร์วง LAN..."
exec .venv/bin/python pilot/pilot_runner.py
