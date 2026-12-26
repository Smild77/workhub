# WorkHub — กติกาโครงสร้าง (อ่านก่อนเขียนโค้ดทุกครั้ง)

เอกสารนี้คือ "สัญญา" ของโปรเจกต์ ทุกคน (และทุก AI) ที่เขียนโค้ดต้องทำตาม ถ้าจำเป็นต้องผิดกติกา ให้แก้เอกสารนี้ก่อนพร้อมเหตุผล

## 1. ภาพรวม

```
เบราว์เซอร์ ──► nginx ──┬── /            frontend/*.html  (ส่งไฟล์ตรง + SSI แปะ partials)
                       ├── /assets/*    frontend/assets/* (cache ยาว)
                       ├── /api/*       Django + django-ninja (JSON เท่านั้น)
                       ├── /admin/*     Django admin (ตั้งค่าระบบ)
                       ├── /print/*     Django (หน้า HTML สำหรับปริ้นเอกสาร)
                       └── /protected/* ไฟล์แนบ (internal เท่านั้น, Django สั่งผ่าน X-Accel-Redirect)
```

โหมด local (ไม่มี nginx): Django ส่ง `frontend/` เองผ่าน `core.frontend` และจำลอง SSI แบบเดียวกัน

## 2. แอปและทิศทางการ import

| แอป | หน้าที่ | import ได้ |
|---|---|---|
| `config` | settings, urls, รวม API | ทุกแอป |
| `core` | สิทธิ์, login, แจ้งเตือน, ไฟล์, audit, เลขเอกสาร, งานตามเวลา | **ห้าม import แอปหมวดใดๆ** |
| `maintenance` | แจ้งซ่อม | core |
| `reviews` | รีวิว/อนุมัติ (ระบบกลาง) | core |
| `documents` | ฟอร์มเอกสาร | core, reviews |
| `demo` | `seed_demo` เท่านั้น ไม่มี model | ทุกแอป |

- หมวดคุยกลับหาหมวดที่ import ตัวเองผ่าน **Django signal** เท่านั้น (เช่น `reviews.signals.review_finished`)
- หมวดลงทะเบียนตัวเองกับ `core.registry` ใน `AppConfig.ready()` (key ห้ามเปลี่ยนหลังใช้งานจริง: `maintenance`, `review`, `documents`)

## 3. ไฟล์ในแต่ละหมวด

| ไฟล์ | ใส่อะไร | ห้ามใส่ |
|---|---|---|
| `models.py` | ข้อมูล + property ง่ายๆ | ตรรกะ flow, การแจ้งเตือน |
| `services.py` | **การเขียนข้อมูลทั้งหมด** + กฎ flow + สิทธิ์ระดับรายการ (`can()`, `available_actions()`) + แจ้งเตือน + audit | การอ่าน HTTP request |
| `selectors.py` | **การอ่านข้อมูล**: list, filter, KPI (ใช้ `core.cache`) | การเขียนข้อมูล |
| `schemas.py` | ninja Schema เข้า/ออก | ตรรกะ |
| `api.py` | Router: รับ → เรียก services/selectors → ส่ง schema | ตรรกะ, query ซับซ้อน |
| `work.py` | กล่องในหน้า "งานของฉัน" (`/api/me/work`) | |
| `jobs.py` | งานตามเวลา (ลงทะเบียนกับ `core.jobs`) | |
| `demo.py` | `seed(users, groups)` และ `reset()` สำหรับ `seed_demo` | |
| `tests/` | `test_services.py`, `test_api.py`, ... | |

## 4. กติกา API

**ทุก endpoint ต้อง login** (ตั้งไว้ที่ `NinjaAPI(auth=...)` ใน `config/api.py`) ยกเว้นที่ประกาศ `auth=None` ซึ่งมีแค่ `/api/auth/login`, `/api/auth/csrf`, `/api/health/live`

- **การยืนยันตัวตน:** session cookie (หน้าเว็บ, ต้องแนบ `X-CSRFToken` ทุก POST/PUT/PATCH/DELETE) หรือ `Authorization: Bearer <token>` (ระบบอื่น, ออก token จากหน้าโปรไฟล์/admin)
- **สิทธิ์ระดับหมวด:** ทุก endpoint ของหมวดใช้ `@require_level(MODULE, Level.X)` จาก `core.permissions`
- **สิทธิ์ระดับรายการ:** อยู่ใน `services.can()` เท่านั้น และทุก object ที่ส่งออกต้องมี `actions: list[str]` = สิ่งที่ผู้ใช้คนนี้ทำได้ตอนนี้ หน้าเว็บแสดงปุ่มตาม `actions` ห้ามคิดสิทธิ์เองฝั่ง JS
- **URL:** คำนามพหูพจน์ ตัวเล็ก ขีดกลาง `/api/maintenance/tickets`, `/api/maintenance/tickets/{number}`, การกระทำ = `POST .../{number}/actions/{action}`
- **รายการแบบแบ่งหน้า:** `{"items": [...], "count": 123, "page": 1, "pages": 5}` ใช้ `core.api_utils.paginate()` (ค่าเริ่ม 25, สูงสุด 100)
- **ค่าสถานะ/ชนิด:** ส่งเป็น **รหัส** (`"in_progress"`) ไม่ส่งข้อความไทย/อังกฤษ หน้าเว็บแปลเอง
- **วันเวลา:** ISO 8601 มี timezone (`2026-12-18T10:30:00+07:00`), วันที่ล้วน `YYYY-MM-DD`
- **Error:** รูปแบบเดียวทั้งระบบ (ทำโดย handler ใน `config/api.py`)
  ```json
  {"code": "validation", "message": "fallback text (English)",
   "errors": [{"field": "note", "code": "required", "message": "..."}]}
  ```
  | HTTP | code |
  |---|---|
  | 400 | `validation` (+ `errors`) หรือรหัสเฉพาะจาก service |
  | 401 | `not_authenticated` |
  | 403 | `forbidden`, `csrf_failed`, `password_change_required` |
  | 404 | `not_found` |
  | 409 | `conflict` (สถานะเปลี่ยนไปแล้ว ฯลฯ) |
  | 422 | `invalid_input` (+ `errors`, schema ไม่ผ่าน) |
  | 429 | `too_many_attempts` |
- **service แจ้ง error ด้วย** `django.core.exceptions.ValidationError(message, code="snake_case", params={"field": "note"})` หรือ `core.errors.Conflict(code)` / `PermissionDenied` ข้อความ (message) เป็นภาษาอังกฤษ ใช้เป็น fallback เท่านั้น
- `/api/admin/*` (จัดการผู้ใช้/กลุ่ม, `core/user_api.py` + `core/user_admin.py`) ใช้ได้เฉพาะ `is_staff`/superuser (`@require_admin`) ถ้า `Profile.must_change_password` เป็นจริง ทุก endpoint ยกเว้น `/me`, `/config`, `/auth/csrf`, `/auth/logout`, `/auth/password` ตอบ 403 `password_change_required` (บังคับใน `core/auth.py`) หน้าเว็บส่งไป `/change-password.html`
- ห้ามส่ง stack trace / ข้อความ exception ดิบออกไป

### View as: ใช้งานในฐานะผู้ใช้อื่น (เครื่องมือทดสอบ)

- ปิดเป็นค่าเริ่ม เปิดด้วย `WORKHUB_ALLOW_VIEW_AS=1` (`core/view_as.py`) เปิดแล้ว superuser ส่ง header `X-WorkHub-As: <user id>` ได้ ฝั่ง API จะใช้ `request.user` = เป้าหมาย และ `request.real_user` = ผู้ดูแล เฉพาะคำขอนั้น ไม่เปลี่ยน session และ CSRF เหมือนเดิม
- ใช้กับ session เท่านั้น คำขอที่ใช้ API token ไม่สนใจ header นี้
- เป้าหมายต้อง active และไม่ใช่ superuser (403 `view_as_target_not_allowed`), ปิดอยู่หรือผู้ส่งไม่ใช่ superuser = 403 `view_as_not_allowed`
- `audit()` เติม `acting_admin` / `acting_admin_username` เองจาก context ของคำขอ (โค้ดใหม่ไม่ต้องทำอะไรเพิ่ม) ประวัติของรายการในหมวดต่างๆ เห็นเป็นชื่อเป้าหมาย
- เปลี่ยนรหัสผ่านและสร้าง/เพิกถอน API token ไม่ได้ (403 `view_as_blocked`) เพราะจะมีผลต่อไปโดยไม่มีชื่อผู้ดูแล; `must_change_password` ของเป้าหมายไม่ถูกบังคับ (ของผู้ดูแลเองยังบังคับ)
- หน้าเว็บเก็บตัวเลือกใน `window.name` (แยกต่อแท็บและต่อ iframe) ตั้งจาก `?as=<id>` แล้วลบออกจาก URL, `api.js` แนบ header ให้, `api.self.*` = เรียกในฐานะตัวเอง ร่างฟอร์ม (`formDraft`) แยกตามคน
- ลิงก์ที่เบราว์เซอร์เปิดเอง (ไฟล์แนบ, `/print/*`, `/admin/`, รูป `<img src="/api/...">`) ไม่มี header จึงทำงานในฐานะผู้ดูแล
- เฟรม: อนุญาตเฉพาะเว็บเดียวกัน (`X-Frame-Options: SAMEORIGIN` + CSP `frame-ancestors 'self'` ทั้ง Django และ nginx)

## 5. กติกาหน้าเว็บ (frontend/)

- HTML ธรรมดา + **Alpine.js** (อยู่ใน `assets/vendor/`) ไม่มีขั้นตอน build ห้ามดึงอะไรจาก CDN
- ทุกหน้าเริ่มด้วย
  ```html
  <!--# include virtual="/partials/head.html" -->
  ...
  <!--# include virtual="/partials/header.html" -->
  ```
- สคริปต์ของหน้าอยู่ที่ `assets/js/pages/<หมวด>/<หน้า>.js` ประกาศ `function <ชื่อ>Page() { return {...} }` แล้วใช้ `<main x-data="<ชื่อ>Page()">`
- เรียก API ผ่าน `api.get/post/put/patch/delete/upload` ใน `assets/js/api.js` เท่านั้น (จัดการ CSRF, 401 → ไปหน้า login, timeout, แปลง error)
- **ข้อความทุกตัวผ่านการแปล:** ใน HTML ใช้ `data-i18n="key"` หรือ `x-text="$t('key')"` ห้ามเขียนข้อความไทย/อังกฤษตรงๆ (ยกเว้นในหน้าคู่มือที่แยกบล็อก `data-lang="th"` / `data-lang="en"`)
- ไฟล์คำแปล `assets/locales/th.json`, `en.json` ใช้ key แบบจุด: `common.save`, `maintenance.status.in_progress`, `errors.note_required` **สองไฟล์ต้องมี key ครบเท่ากัน** (มีเทสต์เช็ก)
- วันที่แสดงผ่าน `fmt.date()`, `fmt.datetime()`, `fmt.ago()` (ไทย = พ.ศ., อังกฤษ = ค.ศ.)
- **ห้ามใช้ `x-html` / `innerHTML` กับข้อมูลจาก server** ใช้ `x-text` เท่านั้น
- ใช้คลาสจาก `assets/css/app.css` ที่มีอยู่ (`card`, `btn`, `badge`, `trow`, `kpi`, `tabs`, `field` ...) ก่อนเพิ่มใหม่
- สไตล์ที่ใช้หน้าเดียวและมีกฎ `@page` ของตัวเอง ให้แยกไฟล์ที่โหลดเฉพาะหน้านั้น (เช่น `assets/css/machine-log.css` พิมพ์แนวนอน ไม่ให้กระทบใบ QR) กติกาเรื่องสีใช้เหมือนกัน
- ออกแบบมือถือก่อน ตรวจที่กว้าง 390px และ 1366px
- ลิงก์หน้ารายละเอียดใช้ query string: `/maintenance/ticket.html?no=MR-6912-0001`
- **สีทุกสีอยู่ใน token** ของ `app.css` ห้ามเขียน hex/rgb ในกฎอื่น (มีเทสต์เช็ก) ดูหัวข้อ "ธีม (Theming)" ด้านล่าง ห้ามใช้ `style=""` ที่ตั้งสี/ระยะซ้ำๆ — ใช้คลาสช่วย (`mb-1`, `fs-sm` ...) หรือเพิ่มคลาสใหม่
- **ห้ามใช้ `window.confirm/alert`** ใช้ `confirmDialog({title, message, confirm, cancel})` ใน `ui.js` (คืน Promise<boolean>, `<dialog>` แบบ modal, Esc ปิด, โฟกัสเริ่มที่ปุ่มยกเลิก) กับทุกการลบ/ยกเลิก/เพิกถอน
- ฟอร์มยาวเก็บร่างในเครื่องด้วย `formDraft(key)` (ไม่เก็บไฟล์) และล้างเมื่อส่งสำเร็จ
- จอกว้างตั้งแต่ 720px: เมนูอยู่ด้านซ้าย เปิด/ย่อได้ (`assets/js/sidebar.js` ตั้ง `<html data-side="open|closed">` ก่อนวาดหน้าแรก) ตั้งแต่ 1200px ขึ้นไปดันเนื้อหาไปทางขวาและจำค่าใน `localStorage["wh-side"]` ต่ำกว่านั้นเริ่มแบบย่อเสมอและเปิดทับหน้า ระยะที่เว้นไว้คือ `--side`
- รายการหลักเป็นตาราง `.list` ทั้งแถวคือลิงก์ ต่ำกว่า 900px แต่ละแถวพับเป็นสองบรรทัด ตั้งแต่ 1200px หน้าแจ้งซ่อมและรีวิวเปิดรายละเอียดด้านขวา (`.split` + `whPanel` ใน `ui.js`) โดยใช้ component เดียวกับหน้าเต็ม (`maintTicketPage(number)`, `reviewRequestPage(number)`) และปุ่มชุดเดียวกัน (`partials/ticket-actions.html`, `reviews-actions.html`) ทำงานเสร็จส่ง event `ticket-changed` / `request-changed` ให้รายการโหลดใหม่ จอแคบกว่านั้นลิงก์เปิดหน้าเต็มตามปกติ
- มือถือ (< 720px): แถบบนเดียว + แถบเมนูล่าง (`.tabbar`) แสดงเฉพาะหมวดที่ `ready` และผู้ใช้มีสิทธิ์; แถบปุ่มของฟอร์มใช้ `.sticky-actions` (ติดเหนือแถบล่าง)

## 6. ภาษา

- ภาษาเริ่มต้น `th` เก็บที่ `Profile.language` (ตามผู้ใช้ทุกเครื่อง) ปุ่ม `TH | EN` อยู่ใน header
- ข้อมูลที่ผู้ใช้พิมพ์เองไม่แปล
- ข้อความฝั่ง Django (admin, หน้าปริ้น) ใช้ gettext + `locale/th/` และ commit ไฟล์ `.mo` ไว้ด้วย

### ธีม (Theming)

- ผู้ใช้เลือกได้ 3 แบบ: ตามระบบ (ค่าเริ่ม) / สว่าง / มืด ปุ่มอยู่ที่เมนูและหน้า login กดวนไปเรื่อยๆ ลำดับการเลือกค่า: `localStorage["wh-theme"]` → `Profile.theme` (จาก `/api/me`, `PUT /api/me/theme`) → ค่าของระบบปฏิบัติการ (`prefers-color-scheme`, ตามสดๆ ในโหมดตามระบบ)
- `assets/js/theme.js` โหลดแบบ synchronous บนสุดของ `partials/head.html` (CSP ห้าม inline script) ตั้ง `<html data-theme="light|dark">` และ `<meta name="theme-color">` ก่อนวาดหน้าแรก จึงไม่กระพริบ ตอนพิมพ์ (`beforeprint`) บังคับเป็นสว่าง
- `app.css` ส่วนบนสุดเป็นบล็อก token: ค่าคงที่ (`:root`), ชุดสว่าง (`:root, :root[data-theme=light]`), ชุดมืด (`:root[data-theme=dark], .board-body`) + สำเนาชุดมืดใน `@media (prefers-color-scheme: dark)` สำหรับกรณีไม่มี JS + สำเนาชุดสว่างใน `@media print` เทสต์ `ThemeCssTests` เช็กว่าสำเนาเหมือนกันทุกตัว และไม่มีสีตรงๆ นอกบล็อก token
- กลุ่มสีสถานะใช้ชื่อเดียวกันทุกเฉด: `--success`, `--success-soft`, `--success-line`, `--success-solid` (ข้อความ / พื้นอ่อน / เส้นขอบ / พื้นเข้มสำหรับตัวหนังสือขาว) เช่นเดียวกับ `warn danger info violet` ตัวหนังสือทุกตัวต้องมี contrast ≥ 4.5:1 ทั้งสองธีมและทุกสีหลักที่ให้เลือก
- **ป้ายสถานะ** (`.badge`) คือวงแหวนที่เติมขึ้นตามความคืบหน้า (`--pie`) + ตัวหนังสือธรรมดา ไม่มีพื้นสี **สีแดงใช้เฉพาะสิ่งที่ผิดปกติ** (เครื่องหยุด เกินกำหนด ไม่อนุมัติ) ความด่วนใช้ `.prio.p-1..4` (แท่ง 3 ระดับ และ `!` แดงเมื่อเครื่องหยุด)
- **ฟอนต์:** หน้าเว็บใช้ IBM Plex Sans Thai หน้าพิมพ์ใช้ Sarabun ไฟล์อยู่ใน `assets/fonts/` (ไม่โหลดจากข้างนอก)
- **ต้องสว่างเสมอ:** QR (`.qr`, `.qr-card`) ดำบนขาว (`--paper`/`--ink`), ลายเซ็นมีพื้นขาว (`.sig-preview`, `.sig-img`), หน้าพิมพ์ (`print.css` และ `@media print`) **ต้องมืดเสมอ:** จอทีวี `.board-body` ใช้ชุดมืดเสมอ
- **เปลี่ยนสีหลัก:** ตั้ง `WORKHUB_ACCENT=#rrggbb` ใน `.env` (ค่าเริ่ม เขียว `#1d7349`) ระบบตรวจว่ามี contrast กับตัวหนังสือขาว ≥ 5.5:1 ถ้าไม่ผ่านหรือรูปแบบผิดจะใช้ค่าเริ่ม ค่านี้และ `WORKHUB_SITE_NAME` ส่งผ่าน `GET /api/config` (ไม่ต้อง login เพื่อให้หน้า login ใช้ได้) แล้ว `ui.js` ตั้ง `--accent` บน `<html>` (เก็บสำเนาใน `localStorage["wh-accent"]` กันกระพริบ) สีกดค้าง สีอ่อน เส้นขอบ และเฉดสำหรับธีมมืดคำนวณใน CSS ด้วย `color-mix()` จาก `--accent` ตัวเดียว ผู้ใช้เลือกสีอื่นจากชุดที่เตรียมไว้ได้ที่ปุ่มจานสี (`pickAccent()` ใน `theme.js`) เก็บเฉพาะเบราว์เซอร์นั้นใน `localStorage["wh-accent-own"]`
- เพิ่มสี/เฉดใหม่: เพิ่ม token ในทั้งชุดสว่างและชุดมืด (เทสต์จะฟ้องถ้าขาดฝั่งใดฝั่งหนึ่ง) แล้วใช้ `var(--ชื่อ)` เท่านั้น

## 7. เลขที่เอกสาร

- ออกผ่าน `core.services.next_document_number(key)` เท่านั้น
- รูปแบบตั้งต่อหมวด เช่น `MR-{yy}{mm}-{seq:4}` ปีเป็น พ.ศ. หรือ ค.ศ. ตาม `WORKHUB_DOC_YEAR` (`be` ค่าเริ่มต้น / `ce`) **ล็อกตอนออกเลขใบแรก:** `next_document_number` บันทึกค่าลงตาราง `core.SystemSetting` (key `doc_year`) แล้วใช้ค่าที่บันทึกตลอดไป (รวมถึงวันที่ที่พิมพ์ใน `document_year`) ถ้าแก้ `.env` ภายหลังค่าใหม่จะถูกละเลย และ `manage.py check --database default` / `migrate` จะเตือน `core.W001`

## 8. ความปลอดภัย

- ห้ามมีรหัสผ่าน/คีย์/IP เซิร์ฟเวอร์ในโค้ด ทุกอย่างมาจาก `.env`
- ห้าม commit ข้อมูลจริง ไฟล์ฐานข้อมูล backup, `.exe`, `__pycache__`
- ไฟล์แนบเปิดผ่าน `/api/files/{id}` ที่เช็กสิทธิ์เสมอ
- API token ใช้ได้กับ endpoint ทั่วไปเท่านั้น: `/me/tokens*`, `/auth/password`, `/me/signature` (POST/DELETE) ต้องใช้ session (`auth=session_auth`) ไม่ให้ token ออก token ใหม่หรือเปลี่ยนรหัสผ่าน
- login ผิดเกินกำหนด → 429 ชั่วคราว (IP อ่านจาก `REMOTE_ADDR`; ถ้าอยู่หลัง proxy ตั้ง `WORKHUB_TRUSTED_PROXIES=N` แล้วใช้รายการที่ N จากขวาของ `X-Forwarded-For` — nginx ตั้งค่านี้เป็น `$remote_addr` ไม่ต่อท้ายค่าที่ client ส่งมา)
- ใช้ HTTPS แม้อยู่ในวงแลน

## 9. เทสต์และการส่งงาน

- ทุก endpoint ใหม่ต้องมีเทสต์อย่างน้อย: ไม่ login → 401, ไม่มีสิทธิ์ → 403, ใช้งานปกติ → 200
- `DJANGO_DEBUG=1 python manage.py test` ต้องผ่านทั้งหมดก่อน commit
- commit ทีละเรื่อง ข้อความ commit ภาษาอังกฤษบอกว่าทำอะไร
