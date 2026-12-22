import os
import platform
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 8000
ADMIN_PASSWORD = "admin1234"  # set once, on the first run only; change it later in the profile page


def get_lan_ip() -> str:
    """ดึง IP วง LAN ของเครื่องปัจจุบัน"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def is_port_free(port: int) -> bool:
    """เช็กว่าพอร์ต 8000 ว่างหรือไม่"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def check_windows_firewall(port: int) -> bool:
    """เช็กว่ามี Firewall Rule สำหรับ WorkHub หรือยัง (เฉพาะ Windows)"""
    if platform.system() != "Windows":
        return True
    result = subprocess.run(
        ["netsh", "advfirewall", "firewall", "show", "rule", f"name=WorkHub Pilot {port}"],
        capture_output=True,
        text=True,
    )
    return result.returncode == 0


def print_qr(url: str) -> None:
    """แสดง QR Code บนหน้าจอ Terminal โดยใช้ qrcode ที่มากับโปรเจค"""
    try:
        import qrcode

        qr = qrcode.QRCode(border=1)
        qr.add_data(url)
        qr.make(fit=True)
        print("  📱 สแกน QR Code ด้านล่างด้วยมือถือ (ต้องอยู่ Wi-Fi/LAN เดียวกัน):\n")
        qr.print_ascii(invert=True)
        print()
    except Exception:
        pass


def main():
    os.chdir(ROOT)
    lan_ip = get_lan_ip()
    lan_url = f"http://{lan_ip}:{PORT}/"

    # 1. เช็กพอร์ต
    if not is_port_free(PORT):
        print(f"\n[X] พอร์ต {PORT} กำลังถูกใช้งานโดยโปรแกรมอื่นอยู่!")
        if platform.system() == "Windows":
            print(f"    เช็กว่าโปรแกรมไหนใช้อยู่: netstat -ano | findstr :{PORT}")
        else:
            print(f"    เช็กว่าโปรแกรมไหนใช้อยู่: lsof -i :{PORT}")
        sys.exit(1)

    # 2. ตั้งค่า Environment สำหรับโหมด Pilot (รองรับการเข้าจากเครื่องอื่นในวง LAN)
    env = os.environ.copy()
    env["DJANGO_DEBUG"] = "1"
    env["WORKHUB_ALLOW_VIEW_AS"] = "1"  # testing aid: admin can use the site as another user
    env["DJANGO_SECURE_COOKIES"] = "0"
    env["WORKHUB_TRUSTED_PROXIES"] = "0"
    env["DJANGO_ALLOWED_HOSTS"] = f"localhost,127.0.0.1,{lan_ip}"
    env["DJANGO_CSRF_TRUSTED_ORIGINS"] = (
        f"http://localhost:{PORT},http://127.0.0.1:{PORT},http://{lan_ip}:{PORT}"
    )

    # 3. เตรียมฐานข้อมูล (รันครั้งแรกจะโหลดบัญชีและข้อมูลทดลองให้อัตโนมัติ)
    db_exists = (ROOT / "db.sqlite3").exists()
    print("    -> กำลังอัปเดตฐานข้อมูล (migrate)...")
    subprocess.run([sys.executable, "manage.py", "migrate", "-v0"], env=env, check=True)

    if not db_exists:
        print("    -> พบการรันครั้งแรก! กำลังสร้างข้อมูลตัวอย่างและบัญชีทดลอง (seed_demo)...")
        subprocess.run([sys.executable, "manage.py", "seed_demo"], env=env, check=True)
        # Only on the first run, so a password changed later is never reset.
        subprocess.run(
            [sys.executable, "manage.py", "shell", "-c",
             "from django.contrib.auth import get_user_model as g; "
             "u = g().objects.get(username='admin'); "
             f"u.set_password('{ADMIN_PASSWORD}'); u.save()"],
            env=env, check=True,
        )

    # 4. แจ้งเตือนเรื่อง Windows Firewall ถ้ายังไม่เคยเปิด
    if not check_windows_firewall(PORT):
        print("\n[!] แจ้งเตือน: ยังไม่พบกฎ Windows Firewall สำหรับพอร์ต 8000")
        print("    หากเครื่องช่าง/มือถือเข้าไม่ได้ ให้เปิด PowerShell แบบ Admin แล้วรันคำสั่งนี้ครั้งเดียว:")
        print(
            f'    netsh advfirewall firewall add rule name="WorkHub Pilot {PORT}" '
            f"dir=in action=allow protocol=TCP localport={PORT}"
        )

    # 5. แสดงสรุปข้อมูล + QR Code สำหรับทีมทดลอง
    print("\n============================================================")
    print("  WorkHub พร้อมทดลองใช้งานแล้ว!")
    print("============================================================")
    print(f"  - เปิดบนเครื่องนี้    : http://127.0.0.1:{PORT}/")
    print(f"  - ให้ช่าง/คนอื่นเข้าที่ : {lan_url}")
    print(f"  - บัญชีผู้ดูแล       : admin / {ADMIN_PASSWORD} (ถ้ายังไม่ได้เปลี่ยน)")
    print("  - บัญชีทดลองอื่นๆ     : demo1234 (เปลี่ยนหรือเพิ่มผู้ใช้เองในระบบ)")
    print("  - กด Ctrl+C เพื่อหยุดการทำงาน")
    print("============================================================\n")

    if lan_ip != "127.0.0.1":
        print_qr(lan_url)

    # 6. งานตามเวลา (เตือนเรื่องค้าง, ซิงก์สถานะเอกสาร, ล้างแจ้งเตือนเก่า) รันคู่กับเว็บ
    jobs = subprocess.Popen(
        [sys.executable, "manage.py", "run_jobs", "--loop", "--interval", "300"], env=env
    )

    # 7. รันเซิร์ฟเวอร์เปิดรับทุกเครื่องในวง LAN (0.0.0.0)
    # --noreload: one web process (no file watcher), so Ctrl+C reliably stops everything.
    web = subprocess.Popen(
        [sys.executable, "manage.py", "runserver", "--noreload", f"0.0.0.0:{PORT}"], env=env
    )
    try:
        web.wait()
    except KeyboardInterrupt:
        pass
    finally:
        for proc in (web, jobs):
            if proc.poll() is None:
                proc.terminate()
        for proc in (web, jobs):
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        print("\nปิดระบบ WorkHub เรียบร้อยแล้วครับ")


if __name__ == "__main__":
    main()
