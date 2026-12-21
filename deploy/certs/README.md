# ใบรับรอง HTTPS (โฟลเดอร์นี้ไม่ขึ้น git)

`scripts/make-certs.sh` (เรียกให้เองตอน `./scripts/start.sh`) สร้างไฟล์ที่นี่:

| ไฟล์ | คืออะไร |
|---|---|
| `ca.crt` | ใบรับรองของ "CA บริษัท" — **ไฟล์นี้แหละที่ต้องติดตั้งบนเครื่องผู้ใช้** (แจกให้คนอื่นได้) |
| `ca.key` | กุญแจของ CA — **เก็บเป็นความลับ ห้ามแจก ห้ามส่งออกจากเซิร์ฟเวอร์** |
| `server.crt`, `server.key` | ใบรับรองของเว็บ (อายุ ~2 ปี) nginx ใช้ไฟล์นี้ |

**เรื่อง `ca.key` (สำคัญ):** nginx ใช้แค่ `server.crt` กับ `server.key` (docker-compose mount เฉพาะสองไฟล์นี้ และ `.dockerignore` กันทั้งโฟลเดอร์ไม่ให้เข้า image) หลังออกใบรับรองเสร็จ ควรย้าย `ca.key` ออกไปเก็บที่ปลอดภัยนอกเซิร์ฟเวอร์ (USB / เครื่องผู้ดูแล) ถ้าต้องต่ออายุ `server.crt` หรือเพิ่ม IP ค่อยก๊อปกลับมาชั่วคราวแล้วรัน `./scripts/make-certs.sh` จากนั้นลบออกอีกครั้ง อย่างน้อยที่สุดอย่าให้ `ca.key` อยู่ในคอนเทนเนอร์ใดๆ

ติดตั้ง `ca.crt` ครั้งเดียวต่อเครื่อง เบราว์เซอร์จะไม่เตือน "ไม่ปลอดภัย" อีก
ถ้าต่ออายุ `server.crt` หรือเพิ่ม IP ใหม่ (`./scripts/make-certs.sh <IP>`) ใช้ `ca.crt` เดิมได้เลย ไม่ต้องติดตั้งใหม่

ก๊อป `ca.crt` ออกจากเซิร์ฟเวอร์ (เช่น `scp user@server:/path/to/workhub/deploy/certs/ca.crt .`) แล้วส่งให้ผู้ใช้ทาง USB / แชร์ไฟล์ภายในบริษัท

## Windows (Chrome / Edge)

1. ดับเบิลคลิก `ca.crt` → **Install Certificate…**
2. เลือก **Local Machine** (หรือ Current User) → Next
3. เลือก **Place all certificates in the following store** → Browse → **Trusted Root Certification Authorities** → OK → Next → Finish
4. ปิดแล้วเปิดเบราว์เซอร์ใหม่ (Firefox ใช้ที่เก็บของตัวเอง: Settings → Privacy & Security → View Certificates → Authorities → Import)

## Android

1. ส่ง `ca.crt` เข้าเครื่อง (LINE Keep, USB, อีเมล)
2. Settings → Security (ความปลอดภัย) → More security settings → **Install from device storage** → **CA certificate** → Install anyway → เลือกไฟล์ `ca.crt`
   (ชื่อเมนูต่างกันตามยี่ห้อ ลองค้นคำว่า "CA certificate" ในหน้า Settings)
3. ถ้าเครื่องไม่เคยตั้งล็อกหน้าจอ ระบบจะให้ตั้งก่อน

## iPhone / iPad

1. เปิดไฟล์ `ca.crt` ใน Safari หรือ Files → กด **Allow** เพื่อดาวน์โหลดโปรไฟล์
2. Settings → **Profile Downloaded** (ด้านบนสุด) → Install → ใส่รหัสเครื่อง → Install
3. **สำคัญ:** Settings → General → About → **Certificate Trust Settings** → เปิดสวิตช์ **WorkHub Internal CA**
