"""Checks that this computer has what WorkHub needs. For anything missing it says what
it is, shows the command, asks, and installs it only after a "y".

local.cmd, pilot.cmd and pilot.sh run this before they start the site. It runs before
anything is installed, so it may only use the standard library.

    python scripts/check_pc.py            packages and port
    python scripts/check_pc.py --phones   also Windows Firewall, so phones can open the site
"""

import json
import os
import platform
import re
import shlex
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OLDEST_PYTHON = (3, 11)  # Pillow 13 has no build for 3.10. Also in check-pc.cmd and pilot.sh.
WINDOWS = os.name == "nt"
VENV_PYTHON = os.path.join(".venv", "Scripts", "python.exe") if WINDOWS else ".venv/bin/python"
PORT = 8000
RULE = f"WorkHub Pilot {PORT}"  # the name pilot.cmd always used: PCs that have it are not asked again
YES = {"y", "yes", "ใช่", "ั", "ํ"}  # the last two are the Y key while the keyboard is set to Thai


def row(ok, text):
    print(f"  {'[มี]  ' if ok else '[ขาด] '} {text}")


def show(command):
    return subprocess.list2cmdline(command) if WINDOWS else shlex.join(command)


def ask(question):
    try:
        answer = input(f"  {question} พิมพ์ y แล้วกด Enter (กด Enter เฉยๆ = ไม่): ")
    except EOFError:  # nobody there to answer
        print()
        return False
    return answer.strip().lower() in YES


# --- Packages -------------------------------------------------------------------------

PROBE = """
import importlib.metadata as m, json, sys
print(json.dumps({"python": sys.version_info[:2], "program": getattr(sys, "_base_executable", sys.executable),
                  "packages": {str(d.metadata["Name"]): d.version for d in m.distributions()}}))
"""


def look_in_venv():
    """What .venv holds, or None when it is not there or cannot be used."""
    if not os.path.exists(VENV_PYTHON):
        return None
    result = subprocess.run([VENV_PYTHON, "-c", PROBE], capture_output=True, encoding="utf-8", errors="replace")
    if result.returncode:  # e.g. the Python it was made with has been uninstalled
        return None
    venv = json.loads(result.stdout)
    return venv if tuple(venv["python"]) >= OLDEST_PYTHON and "pip" in venv["packages"] else None


def wanted():
    """{"Django": "5.2.20", ...}: every line of requirements-local.txt is pinned with ==."""
    text = (ROOT / "requirements-local.txt").read_text(encoding="utf-8")
    lines = [line.split("#")[0].strip() for line in text.splitlines()]
    return dict(line.split("==") for line in lines if line)


def missing_packages(wanted, installed):
    def plain(name):
        return re.sub(r"[-_.]+", "-", name).lower()

    have = {plain(name): version for name, version in installed.items()}
    return [name for name, version in wanted.items() if have.get(plain(name)) != version]


def packages_missing(venv):
    """Text for the list, or "" when everything is there."""
    if venv is None:
        return f"แพ็กเกจของ WorkHub ทั้งหมด {len(wanted())} ตัว"
    names = missing_packages(wanted(), venv["packages"])
    if names:
        return f"แพ็กเกจของ WorkHub {len(names)} ตัว: {', '.join(names)}"
    if subprocess.run([VENV_PYTHON, "-m", "pip", "check"], capture_output=True).returncode:
        return "ของที่แพ็กเกจของ WorkHub ต้องใช้ (ลงไว้ไม่ครบ)"
    return ""


def explain(output):
    """Why pip failed, in plain words."""
    text = output.lower()
    if re.search(r"certificate|sslerror", text):
        return "เน็ตนี้สลับใบรับรองความปลอดภัยระหว่างทาง เจอบ่อยในเน็ตบริษัท ลองใช้เน็ตบ้าน หรือให้ IT เปิดทางไป pypi.org"
    if re.search(r"proxy|timed out|connection|getaddrinfo|name resolution|max retries|http error", text):
        return "ต่อ pypi.org ไม่ได้ ดูว่าเน็ตใช้ได้ไหม ถ้าเป็นเน็ตบริษัทอาจถูกกั้น ลองใช้เน็ตบ้าน หรือถาม IT"
    if re.search(r"winerror (5|32)\b|permission denied|access is denied", text):
        return "มีโปรแกรมเปิดไฟล์ใน .venv ค้างอยู่ ปิดหน้าต่าง WorkHub กับ VS Code แล้วรันใหม่"
    if re.search(r"no space left|winerror 112", text):
        return "ที่ว่างในไดรฟ์ไม่พอ"
    if "ensurepip" in text:  # Debian/Ubuntu keep venv in a package of its own
        return "ลง python3-venv ก่อน: sudo apt install -y python3-venv"
    if re.search(r"no matching distribution|failed building|requires a different python", text):
        return f"แพ็กเกจบางตัวใช้กับ Python {platform.python_version()} ไม่ได้ ลง Python 3.13 แล้วรันใหม่"
    return "ก๊อปข้อความข้างบนไปถามคนดูแลได้เลย"


def install_packages(new_venv):
    commands = [[VENV_PYTHON, "-m", "pip", "install", "-r", "requirements-local.txt"]]
    if new_venv:
        # --clear: a .venv that is there but broken is emptied first
        clear = ["--clear"] if os.path.exists(".venv") else []
        commands.insert(0, [sys.executable, "-m", "venv", *clear, ".venv"])

    print("\nแพ็กเกจของ WorkHub")
    print("  โหลดจาก pypi.org (ทั้งชุดราว 25 MB) ลงในโฟลเดอร์ .venv ของโปรเจกต์นี้ที่เดียว ไม่ยุ่งกับโปรแกรมอื่น")
    for command in commands:
        print(f"  คำสั่ง: {show(command)}")
    if not ask("ลงให้เลยไหม?"):
        print("  ยังไม่ได้ลงอะไร WorkHub เลยยังรันไม่ได้ จะลงเองก็ก๊อปคำสั่งข้างบนไปพิมพ์ได้")
        return False

    print("  กำลังลง ครั้งแรกใช้เวลาราว 1 นาที ...", flush=True)
    env = {**os.environ, "PIP_QUIET": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1"}
    for command in commands:
        process = subprocess.Popen(
            command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace"
        )
        output = ""
        for line in process.stdout:
            print(f"    {line}", end="", flush=True)
            output += line
        if process.wait():
            print(f"\n  [X] ลงไม่สำเร็จ: {explain(output)}")
            return False
    venv = look_in_venv()
    left = packages_missing(venv)
    print(f"  [X] ลงแล้วแต่ยังขาด{left}" if left else "  ลงเสร็จแล้ว")
    return not left


# --- Port -----------------------------------------------------------------------------


def port_in_use(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def port_user(port):
    """" โดย python.exe (PID 1234)" on Windows, "" when it cannot be told."""
    if not WINDOWS:
        return ""
    netstat = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, encoding="utf-8", errors="replace")
    for parts in map(str.split, netstat.stdout.splitlines()):
        if len(parts) == 5 and parts[1].endswith(f":{port}") and parts[2].endswith(":0"):
            tasks = subprocess.run(
                ["tasklist", "/fi", f"PID eq {parts[4]}", "/fo", "csv", "/nh"],
                capture_output=True, encoding="utf-8", errors="replace",
            )
            return f" โดย {tasks.stdout.strip().split(',')[0].strip(chr(34))} (PID {parts[4]})"
    return ""


# --- Windows Firewall -----------------------------------------------------------------


def powershell(script):
    return subprocess.run(
        ["powershell", "-NoProfile", "-Command", script], capture_output=True, encoding="utf-8", errors="replace"
    )


def firewall_commands(program):
    """The PowerShell commands still needed before phones get in. Empty when it is open.

    Pressing Cancel when Windows first asks about Python leaves rules that block it,
    and those win over any rule that allows the port, so they have to go too.
    """
    program = program.replace("'", "''")
    found = powershell(
        "$ErrorActionPreference = 'SilentlyContinue'; "
        "Get-NetFirewallRule -Direction Inbound -Action Block -Enabled True | Where-Object "
        f"{{ ($_ | Get-NetFirewallApplicationFilter).Program -eq '{program}' }} | ForEach-Object {{ 'BLOCK ' + $_.Name }}; "
        f"Get-NetFirewallRule -DisplayName '{RULE}' | Where-Object {{ $_.Enabled -eq 'True' }} | ForEach-Object {{ 'OPEN' }}"
    ).stdout.splitlines()
    commands = [
        "Disable-NetFirewallRule -Name '{}'".format(line[6:].replace("'", "''"))
        for line in found if line.startswith("BLOCK ")
    ]
    if "OPEN" not in found:
        commands.append(
            f"New-NetFirewallRule -DisplayName '{RULE}' -Direction Inbound -Action Allow -Protocol TCP -LocalPort {PORT}"
        )
    return commands


def open_firewall(program, commands):
    print("\nให้มือถือเข้าเว็บในเครื่องนี้ได้")
    print(f"  ตั้ง Windows Firewall ให้เปิดเฉพาะพอร์ต {PORT} ต้องใช้สิทธิ์แอดมิน Windows จะถามยืนยันอีกที")
    print("  คำสั่ง (PowerShell แบบแอดมิน):")
    for command in commands:
        print(f"    {command}")
    if ask("เปิดให้เลยไหม?"):
        inner = "; ".join(commands).replace("'", "''")
        powershell(
            "Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden "
            f"-ArgumentList '-NoProfile','-Command','{inner}'"
        )
        if not firewall_commands(program):
            print(f"  เปิดแล้ว เลิกใช้เมื่อไหร่ ปิดคืนด้วย: Remove-NetFirewallRule -DisplayName '{RULE}'")
            return
        print("  [X] ยังเปิดไม่ได้ น่าจะไม่มีสิทธิ์แอดมิน ส่งคำสั่งข้างบนให้ IT เปิดให้")
    print("  ข้ามไปก่อน: เปิดเว็บในเครื่องนี้ได้ แต่มือถืออาจเข้าไม่ได้")


# --------------------------------------------------------------------------------------


def main(args):
    os.chdir(ROOT)
    print("\nเช็กเครื่องก่อนรัน WorkHub")
    row(True, f"Python {platform.python_version()}")

    # First: pip cannot replace files of a WorkHub that is still running.
    if port_in_use(PORT):
        print(f"  [ติด]  พอร์ต {PORT} ถูกใช้อยู่{port_user(PORT)}")
        print("         ถ้าเป็นหน้าต่าง WorkHub ที่เปิดค้างไว้ ปิดก่อนแล้วรันใหม่")
        return 1
    row(True, f"พอร์ต {PORT} ว่าง")

    venv = look_in_venv()
    packages = packages_missing(venv)
    row(not packages, packages or f"แพ็กเกจของ WorkHub ครบ {len(wanted())} ตัว")

    program = venv["program"] if venv else getattr(sys, "_base_executable", sys.executable)
    firewall = firewall_commands(program) if "--phones" in args and WINDOWS else None
    if firewall is not None:
        row(not firewall, "Windows Firewall " + ("ยังไม่ให้มือถือเข้า" if firewall else "ให้มือถือเข้าได้"))

    if packages or firewall:
        print("\nถ้าเป็นเครื่องบริษัท ถาม IT ก่อนลงหรือเปิดอะไรเพิ่ม")
    if packages and not install_packages(new_venv=venv is None):
        return 1
    if firewall:
        open_firewall(program, firewall)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
