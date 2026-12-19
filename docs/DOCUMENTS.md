# หมวดฟอร์มเอกสาร (`documents`, module key `documents`)

กรอกฟอร์มในเว็บจากแม่แบบ Word/Excel ของบริษัท ได้ไฟล์หน้าตาเหมือนฟอร์มกระดาษเดิม (ดาวน์โหลดไปพิมพ์จาก Word/Excel) เก็บตามวัน และส่งเข้าระบบรีวิวได้
อ่านคู่กับ `docs/ARCHITECTURE.md` และ `docs/REVIEWS.md` ถ้าโค้ดต้องต่างจากนี้ ให้แก้เอกสารนี้พร้อมเหตุผล (ข้อ 12)

## 1. ภาพรวม

```
แม่แบบ .docx/.xlsx ที่มี {{ ช่อง:ชนิด }} ──นำเข้า (MANAGE)──► FormTemplate (Rev) + รายการช่อง
                                                                   │
ผู้ใช้กรอกฟอร์มในเว็บ (สร้างจากรายการช่อง) ──────────────────► Document (data JSON, เลขที่, วันที่เอกสาร)
                                                                   │
ดาวน์โหลด = เขียนค่าลงไฟล์ต้นฉบับ "ตอนกด" (ไม่เก็บไฟล์ผล) ◄─────────┤
ส่ง = ถ้าหมวดมีสายรีวิว → สร้างไฟล์แล้ว reviews.services.submit(source=document)
```

- ไฟล์ต้นฉบับไม่ถูกแก้ แก้แม่แบบ = Rev ใหม่ เอกสารเก่าชี้ Rev เดิม ดาวน์โหลดได้หน้าตาเดิมตลอด
- **การพิมพ์ (แบบ ก):** ดาวน์โหลด .docx/.xlsx ที่กรอกแล้วไปพิมพ์จาก Word/Excel ไม่มี LibreOffice/PDF บนเซิร์ฟเวอร์ในขั้นนี้
- ไลบรารี (เพิ่มใน requirements.txt และ requirements-local.txt): `docxtpl==0.20.2` (ดึง `python-docx`, `jinja2`, `lxml`), `python-docx==1.2.0`, `openpyxl==3.1.5`, `defusedxml==0.7.1` (openpyxl ใช้กันไฟล์ XML อันตรายอัตโนมัติเมื่อติดตั้ง)

## 2. ไวยากรณ์ช่องในแม่แบบ

เขียนในไฟล์ตรงจุดที่ต้องกรอก: `{{ ชื่อ }}` หรือ `{{ ชื่อ:ชนิด }}`

- **ชื่อ:** `^[a-z][a-z0-9_]{0,39}$` (อังกฤษตัวเล็ก ตัวเลข ขีดล่าง) ป้ายภาษาไทยตั้งในเว็บตอนนำเข้า
- **ชนิดที่ผู้ใช้กรอก:**

| ชนิด | ในเว็บ | ลง Word | ลง Excel (เซลล์ที่มีแค่ช่องนี้) |
|---|---|---|---|
| `text` (ค่าเริ่ม) | บรรทัดเดียว ≤200 | ข้อความ | ข้อความ |
| `longtext` | หลายบรรทัด ≤2000 | ขึ้นบรรทัดใหม่ได้ (`docxtpl.RichText`) | ข้อความ + wrap |
| `number` | ตัวเลข | `1,250` (ทศนิยมเท่าที่กรอก) | ตัวเลขจริง |
| `money` | ตัวเลข 2 ตำแหน่ง ≥0 | `1,250.00` | ตัวเลขจริง รูปแบบ `#,##0.00` |
| `date` / `date(long)` | เลือกวันที่ | `18 ธ.ค. 2569` / `18 ธันวาคม 2569` | ข้อความแบบเดียวกัน |
| `select(ก\|ข\|ค)` | ตัวเลือก | ข้อความที่เลือก | ข้อความ |
| `check` | ติ๊ก | `☑` / `☐` | `☑` / `☐` |
| `sum(ชื่อฐาน)` | คำนวณให้ (ไม่ต้องกรอก) | ผลรวมของช่อง number/money ชื่อ `ฐาน` และ `ฐาน_1`…`ฐาน_N` รูปแบบ money | ตัวเลขจริง |

- ปีในวันที่: พ.ศ./ค.ศ. ตาม `WORKHUB_DOC_YEAR` (`core.services.document_year`) ชื่อเดือนภาษาไทย
- **แถวตาราง (ฟอร์มกระดาษมีจำนวนแถวตายตัว):** ช่องที่ชื่อลงท้าย `_1`, `_2`, … และมีชื่อฐานเดียวกัน (`item_1`, `amount_1`, `item_2`, `amount_2`, …) หน้าเว็บจัดเป็นตาราง N แถวให้เอง ไม่ต้องเขียน loop
- **ช่องระบบ (ใส่ให้อัตโนมัติ ห้ามใส่ชนิด ห้ามใช้ชื่อเหล่านี้เป็นช่องกรอก):**
  `doc_number`, `doc_date` (วันที่เอกสาร แบบสั้น), `doc_date_long`, `today`, `title`, `requester` (ชื่อผู้ขอ), `department` (ของผู้ขอ — ดูข้อ 4), `requester_sign`,
  `step1_name` … `step9_name` (ผู้อนุมัติขั้นนั้น), `step1_date` … `step9_date`, `step1_sign` … `step9_sign`,
  และ `<ชื่อ>_text` = จำนวนเงินเป็นตัวอักษรไทย ("หนึ่งพันสองร้อยห้าสิบบาทถ้วน") สำหรับทุกช่อง `money` และ `sum`
- `*_sign` = รูปลายเซ็นจาก `Profile.signature` สูงประมาณ 1.2 ซม. (Word: `docxtpl.InlineImage`; Excel: `openpyxl.drawing.image.Image` วางที่เซลล์นั้น แล้วล้างข้อความในเซลล์) ไม่มีลายเซ็น/ยังไม่อนุมัติ → ว่าง; `requester_sign` ใส่ตั้งแต่ส่งเอกสารครั้งแรก (ร่างไม่มี), `stepN_sign/name/date` ใส่เฉพาะเอกสารที่ `approved`/`done` เท่านั้น (กำลังรีวิว/ไม่อนุมัติ/ยกเลิก → ว่าง)
  - `stepN_*` มาจากเรื่องรีวิวที่ผูกกับเอกสาร: คนแรกที่ **อนุมัติ** ในขั้น N (เรียงตาม `decided_at`) ใช้ลายเซ็นและชื่อของคนที่กดจริง (`decided_by`) ขั้นที่ยังไม่ผ่านหรือข้ามไป → ว่าง
- ห้ามมี `{%` `%}` `{#` `#}` หรือ `{{ }}` ที่ไม่ตรงไวยากรณ์ → นำเข้าไม่ผ่าน

## 3. นำเข้าและเขียนค่า (`documents/templating/`)

- `parse.py` — อ่านไฟล์ คืน `(fields, errors, warnings)`
  - Word: ใช้ `DocxTemplate(...).init_docx()` แล้ว `patch_xml(get_xml())` (รวม run ที่ Word แตกกลาง `{{ }}` ให้เอง) ทั้ง body, header, footer
  - Excel: openpyxl ทุกชีตทุกเซลล์ที่เป็นข้อความ
  - error มีตำแหน่ง (`body`/`header`/`ชีต!B5`) และรหัส: `bad_tag`, `unclosed_tag`, `bad_name`, `unknown_type`, `reserved_name`, `type_conflict` (ชื่อเดียวกันคนละชนิด), `statement_not_allowed`, `no_fields`, `too_many_fields` (>200), `bad_sum` (ฐานของ sum ไม่มีช่อง number/money)
  - warning: Excel ที่มี shape/textbox (`xdr:sp` ใน `xl/drawings/*.xml`) → "รูปทรง/กล่องข้อความจะหายตอนเขียนค่า"
- `render.py` — `render(template, values: dict, system: dict) -> (bytes, filename, content_type)`
  - Word: subclass `DocxTemplate` override `patch_xml` = `super().patch_xml()` แล้วตัด `:ชนิด` ออกจากทุก `{{ }}`; render ด้วย `jinja2.sandbox.SandboxedEnvironment(autoescape=True)` เสมอ (ค่าที่ผู้ใช้กรอกมี `<`, `&` ได้ และแม่แบบที่มีโค้ดแปลกต้องรันไม่ได้)
  - Excel: เซลล์ที่มีแค่ช่องเดียว → เขียนค่าตามชนิด; เซลล์ที่มีข้อความปน → แทนที่เป็นข้อความ; ตั้ง `wb.calculation.fullCalcOnLoad = True` ให้สูตรในแม่แบบ (เช่น `=SUM()`) คำนวณใหม่ตอนเปิด
  - ชื่อไฟล์ผล: `<เลขที่เอกสาร>.docx` / `.xlsx`
- `bahttext.py` — แปลงจำนวนเงินเป็นตัวอักษรไทย (เขียนเอง + เทสต์: 0, 1, 11, 21, 101, 1,000,000, 1,250.50 "…บาทห้าสิบสตางค์", 21,000,021.21)
- **ความปลอดภัยของไฟล์ที่อัปโหลด:** รับเฉพาะ `.docx`/`.xlsx` (ไม่รับ `.docm`/`.xlsm`/`.doc`/`.xls`), ≤10MB, เป็น zip ที่ถูกต้อง และผลรวมขนาดหลังแตก ≤100MB (กัน zip bomb) ก่อนส่งให้ไลบรารีอ่าน

## 4. Model (`documents/models.py`)

- **Category** (หมวดเอกสาร เช่น การเงิน): `name` (unique ≤80), `prefix` (`^[A-Z]{2,5}$`, unique, ห้าม `MR`, `RV`), `groups` (M2M Group, blank — กลุ่มที่ **เห็นเอกสารทุกใบ** ในหมวดนี้), `review_route` (FK `reviews.ReviewRoute`, null = ไม่ต้องรีวิว, PROTECT), `is_active`, `order`
- **FormTemplate**: `category` (PROTECT), `code` (≤20 เช่น `FN-01`), `name` (≤120), `revision` (1, 2, …), `kind` (`docx`|`xlsx`), `source` (FileField, `upload_to` ใต้ `templates/`), `fields` (JSON: `[{"name","type","options","label","required","help","row_group","order"}]`), `amount_field` (ชื่อช่อง money/sum ที่เป็น "ยอดเงิน" ของเอกสาร, blank), `status` (`draft`|`active`|`retired`), `warnings` (JSON), `created_by`, `created_at`, `activated_at`
  - unique (`code`, `revision`); มี `active` ได้แค่ Rev เดียวต่อ `code`
- **Document**: `number` (unique, `{prefix}-{yy}{mm}-{seq:4}` จาก `next_document_number(category.prefix)` **ออกตอนสร้างร่าง**), `category`, `template` (PROTECT — Rev ที่ใช้), `title` (≤200), `data` (JSON ค่าที่กรอก), `doc_date` (db_index), `status` (`draft`|`in_review`|`changes`|`approved`|`rejected`|`cancelled`|`done`, db_index), `requester` (FK user), `department` (≤100, ตั้งต้นจาก `Profile.department`), `amount` (Decimal 14,2 null), `review` (FK `reviews.ReviewRequest` null, SET_NULL), `created_by`, `created_at`, `updated_at`, `submitted_at`
  - `get_absolute_url()` → `/documents/doc.html?no=<number>`; `__str__` → `"<number> <title>"`
- **DocumentEvent**: `document`, `actor`, `kind`, `code`, `params`, `note`, `created_at` (แบบ `TicketEvent`) — codes: `created`, `edited`, `submitted`, `resubmitted`, `review_changes`, `review_approved`, `review_rejected`, `review_cancelled`, `done`, `cancelled`, `downloaded`
- **core:** เพิ่ม `Profile.department` (≤100, blank) + แก้ได้ในหน้าโปรไฟล์ (`PATCH /api/me` หรือ endpoint ที่เหมาะ) และ admin, ส่งออกใน `/api/me`
- แม่แบบเก็บเป็น FileField ของ FormTemplate (ไม่ใช่ Attachment) ดาวน์โหลดต้นฉบับได้เฉพาะ MANAGE ผ่าน API ที่เช็กสิทธิ์ (ใช้ `_send_file` แบบเดียวกับ core)

## 5. สิทธิ์ (ModuleAccess `documents`)

| ระดับ | ทำอะไรได้ |
|---|---|
| VIEW | เห็นเอกสารของหมวดที่กลุ่มตัวเองอยู่ใน `category.groups` + เอกสารที่ตัวเองเป็นผู้ขอ/ผู้สร้าง |
| USE | + สร้าง/กรอก/ส่ง เอกสารของตัวเอง ในทุกหมวดที่ active |
| MANAGE | + เห็นทุกหมวด จัดการหมวดและแม่แบบ |

- `can_view(user, doc)` = MANAGE หรือ ผู้ขอ/ผู้สร้าง หรือ อยู่ในกลุ่มของหมวด (**ยกเว้นร่างของคนอื่น** — ร่างเห็นได้เฉพาะผู้ขอ/ผู้สร้าง/MANAGE) หรือ **เห็นเรื่องรีวิวที่ผูกอยู่** (`reviews.services.can_view`) — ผู้รีวิวจึงเปิดเอกสารที่ตัวเองต้องอนุมัติได้แม้ไม่มีสิทธิ์หมวดนี้ (ยังต้องมี `documents` ≥ VIEW ถ้าจะเข้าผ่าน API นี้; ไม่มี → ดูจากไฟล์ในหน้ารีวิวแทน)
- ไม่เกี่ยวข้อง → 404

## 6. Flow (`documents/services.py`)

1. `create_draft(user, template, *, title, doc_date, data, department)` — template ต้อง `active` และหมวด active; ตรวจค่าตามชนิด (required, ยาวเกิน, ตัวเลข, select ต้องอยู่ในตัวเลือก, วันที่) → error code `required`, `too_long`, `invalid_number`, `invalid_choice`, `invalid_date`, field = `data.<ชื่อช่อง>`; `doc_date` ห้ามอนาคต (`in_future`)
2. `update_draft(...)` — เฉพาะผู้สร้าง ตอน `draft` หรือ `changes`
3. `submit(user, doc, *, note="")` — ตอน `draft`: หมวดมี `review_route` → render ไฟล์ แล้ว `reviews.services.submit(user, title=str(doc), description=note, route=..., files=[ไฟล์], source=doc, source_module="documents")` → `in_review` เก็บ `doc.review`; ไม่มีสายรีวิว → `done`
   ตอน `changes`: render ไฟล์ใหม่ → `reviews.services.resubmit(user, doc.review, note=note, files=[ไฟล์], version=doc.review.version)` → `in_review`
4. `cancel(user, doc, note)` — ผู้สร้าง (draft/changes/in_review) หรือ MANAGE; ถ้ามีเรื่องรีวิว active → `reviews.services.cancel(...)` (สถานะเอกสารเปลี่ยนตาม signal)
5. `delete_draft(user, doc)` — ร่างที่ยังไม่เคยส่ง ลบได้โดยผู้สร้าง (เลขที่หายไปหนึ่งเลข ไม่เป็นไร) — audit
6. **รับ signal จาก reviews** (`documents/receivers.py` ต่อใน `apps.ready()`, เช็ก `source_module == "documents"`): `changes_requested` → `changes`; `review_finished` → `approved` / `rejected` / `cancelled`; แจ้งผู้ขอ (`documents.changes`, `documents.approved`, `documents.rejected`) และ event
7. `render_file(user, doc)` — ใครเห็นเอกสารได้ก็ดาวน์โหลดได้ ใส่ลายเซ็นตามข้อ 2 → event `downloaded` + audit ทุกครั้ง
- กันสองคนแก้พร้อมกัน: `update_draft`/`submit` รับ `updated_at` ที่หน้าเว็บเห็น ไม่ตรง → `Conflict("status_changed")`
- ทุกการเขียน: `transaction.atomic`, `select_for_update`, audit

### แม่แบบ (MANAGE)
- `import_template(user, *, category, code, name, file)` → Rev ใหม่ (revision = สูงสุดของ code + 1) สถานะ `draft` พร้อม fields ที่อ่านได้ ถ้ามี Rev ก่อนหน้า คัดลอก label/required/help ของช่องชื่อเดียวกันมาให้; มี error → ไม่สร้าง ส่ง 400 `template_invalid` พร้อม `errors` (field `file`, message มีตำแหน่ง)
- `update_template(user, tpl, data)` — แก้ `name`, label/required/help/order ของแต่ละช่อง, `amount_field` ได้เฉพาะตอน `draft`; ตอน `active` แก้ได้แค่ `name`
- `activate(user, tpl)` — `draft` → `active`, Rev ที่ active ก่อนหน้าของ code เดียวกัน → `retired`
- `retire(user, tpl)`
- `test_render(user, tpl, values)` — สร้างไฟล์ทดลองจากค่าตัวอย่าง (ไม่บันทึก) ให้ผู้ดูแลเช็กตำแหน่งก่อนเปิดใช้

### หมวด (MANAGE)
- `create_category`, `update_category` — errors `required`, `too_long`, `name_taken`, `prefix_invalid`, `prefix_taken`, `prefix_reserved`; เปลี่ยน prefix ได้เฉพาะหมวดที่ยังไม่มีเอกสาร (`prefix_locked`)

## 7. API (`/api/documents`, ทุกตัวมี `@require_level`)

| method + path | ระดับ | หมายเหตุ |
|---|---|---|
| GET `/dashboard` | VIEW | `{today, my_drafts, my_changes, in_review, approved_this_month, amount_this_month}` ในขอบเขตที่เห็น |
| GET `/documents` | VIEW | `scope` = `mine` \| `all` (ที่เห็นได้), `date_from`, `date_to`, `category`, `template` (code), `status`, `q` (เลข/เรื่อง/ผู้ขอ), `page`, `size` เรียง `-doc_date, -number` |
| POST `/documents` | USE | JSON `{template_id, title, doc_date, department, data}` → 201 detail (draft) |
| GET `/documents/{number}` | VIEW | detail: ฟิลด์ทั้งหมด + `template{id, code, name, revision, kind, fields}`, `review{number, status, current_step, waiting_on}` (ถ้ามี), `events`, `actions` (`edit`, `submit`, `cancel`, `delete`, `download`) |
| PATCH `/documents/{number}` | USE | `{title, doc_date, department, data, updated_at}` |
| POST `/documents/{number}/submit` | USE | `{note, updated_at}` |
| POST `/documents/{number}/cancel` | USE | `{note}` |
| DELETE `/documents/{number}` | USE | ร่างเท่านั้น → 204 |
| GET `/documents/{number}/file` | VIEW | ไฟล์ที่กรอกแล้ว (attachment) |
| GET `/templates` | VIEW | USE เห็น active จัดกลุ่มตามหมวด; MANAGE ส่ง `all=1` เห็นทุก Rev |
| POST `/templates` | MANAGE | multipart `file`, `category_id`, `code`, `name` |
| GET/PATCH `/templates/{id}` | VIEW / MANAGE | |
| POST `/templates/{id}/activate`, `/retire` | MANAGE | |
| POST `/templates/{id}/test` | MANAGE | JSON values → ไฟล์ทดลอง |
| GET `/templates/{id}/source` | MANAGE | ไฟล์ต้นฉบับ |
| GET/POST `/categories`, PATCH `/categories/{id}` | VIEW / MANAGE | GET ให้ทุกคน (ไว้กรอง) |

## 8. งานของฉัน (`documents/work.py`)

`changes_needed` (danger): เอกสารของฉันที่ถูกส่งกลับ, `my_drafts` (attention): ร่างที่ยังไม่ส่ง, `in_review` (info): ของฉันที่รอรีวิว (แสดงค้างที่ใครจากเรื่องรีวิว)

## 9. แจ้งเตือน

`documents.changes`, `documents.approved`, `documents.rejected`, `documents.cancelled` ถึงผู้ขอ (params `number`, `title`, `note`) url → `/documents/doc.html?no=...`
(ผู้รีวิวได้แจ้งเตือนจากหมวด review อยู่แล้ว ไม่ต้องซ้ำ)

## 10. ข้อมูลตัวอย่างและไฟล์ตัวอย่าง

- สร้างแม่แบบตัวอย่างด้วยโค้ด (`documents/examples.py`, ใช้ python-docx / openpyxl) และ commit ผลไว้ที่ `frontend/assets/examples/` ให้ดาวน์โหลดจากหน้าคู่มือ/หน้าแม่แบบ เพื่อให้คนทำแม่แบบเห็นวิธีเขียน:
  - `ใบขอเบิกเงิน-ตัวอย่าง.docx` — หัวกระดาษ (ชื่อบริษัทสมมติ "บริษัท ตัวอย่าง จำกัด"), `doc_number`, `doc_date_long`, `requester`, `department`, `pay_to`, `purpose:longtext`, ตาราง 5 แถว `item_N` + `amount_N:money`, `total:sum(amount)`, `total_text`, `pay_method:select(เงินสด|โอนเข้าบัญชี|เช็ค)`, `receipt_attached:check`, ช่องเซ็น `requester_sign` + `step1_sign`…`step3_sign` พร้อม `stepN_name`/`stepN_date` ฟอนต์ TH Sarabun New 16
  - `ใบขออนุมัติซื้อ-ตัวอย่าง.xlsx` — ตาราง 8 แถว `item_N`, `qty_N:number`, `price_N:money` + คอลัมน์รวมเป็นสูตร Excel `=qty*price` และ `=SUM()` ในแม่แบบเอง, `need_by:date`, `vendor`, ช่องเซ็น
- `seed_demo`: หมวด `การเงิน` (FN, สาย "ขออนุมัติซื้อ/เบิกเงิน", กลุ่ม ฝ่ายบัญชี + ผู้บริหาร), `จัดซื้อ` (PO, สายเดียวกัน), `ทั่วไป` (GN, ไม่มีสายรีวิว); แม่แบบตัวอย่างทั้งสอง active; สิทธิ์ documents: ฝ่ายผลิต/ช่าง/หัวหน้าซ่อม USE, ฝ่ายบัญชี USE, ผู้บริหาร MANAGE; เอกสารตัวอย่าง ~10 ใบกระจายหลายวัน ครบทุกสถานะ (ส่งผ่าน reviews จริง) + ลายเซ็นตัวอย่าง (PNG ลายเส้นที่วาดด้วยโค้ด) ให้ prasert, nok, wipa, somchai
- ไฟล์และชื่อบริษัทในตัวอย่างเป็นของสมมติทั้งหมด

## 11. เทสต์ที่ต้องมี

parse (ช่องถูก/ผิดทุกรหัส error, run แตกกลางคำ, header/footer, Excel หลายชีต, reserved/type_conflict, `{% %}` ถูกปฏิเสธ, zip bomb/ไฟล์ปลอมนามสกุล), render (ค่ามี `<>&` แล้วไฟล์ยังเปิดได้, longtext ขึ้นบรรทัด, money/sum/bahttext, วันที่ พ.ศ./ค.ศ., check, ลายเซ็นใส่ได้ทั้ง Word/Excel, สูตร Excel ยังอยู่, แม่แบบที่พยายามเรียก `__class__` ถูก sandbox บล็อก), bahttext, services (ร่าง → ส่ง → รีวิวส่งกลับ → แก้ → ส่งใหม่ (resubmit) → อนุมัติ → ไฟล์มีลายเซ็นของคนที่กด; หมวดไม่มีสาย → done; ยกเลิกระหว่างรีวิว; 409 เมื่อ updated_at ไม่ตรง; Rev ใหม่ไม่กระทบเอกสารเก่า), สิทธิ์ (มองเห็นตามกลุ่มหมวด, ผู้รีวิวเปิดได้, ไม่เกี่ยวข้อง 404, ดาวน์โหลดลง audit), API ทุกตัว (401/403/200)

## 12. บันทึกระหว่างทำ

ที่ทำต่างหรือเพิ่มจากสเปก (backend รอบแรก):

1. ข้อความหลายบรรทัด (longtext) ใน Word ส่งเป็น `\n` ตรงๆ ให้ docxtpl แปลงเป็นขึ้นบรรทัดใหม่ ไม่ใช้ RichText
2. `row_group` ของช่องแบบแถวคือ "t1", "t2", ... และมี `row`, `column` เพิ่ม; ตารางคือกลุ่มชื่อที่มีเลขแถวชุดเดียวกัน ตั้งแต่ 2 แถว
3. ชื่อที่ซ้ำหลังใช้แบบมีชนิดแล้ว เขียนเปล่าๆ ได้ (`{{ x }}` ตามหลัง `{{ x:money }}`); `x_text` เปล่าๆ ใช้ได้เมื่อ x เป็น money/sum
4. `date(long)` เก็บเป็น type "date" กับ options ["long"]
5. `core.errors.AppError` มีรายการ `errors` เพิ่ม เพื่อให้ `template_invalid` คืนทุกข้อผิดพลาดในครั้งเดียว (code `template_invalid`, field "file") และ `config/api.py` แสดงต่อ
6. เพิ่ม `PUT /api/me/department` (ผู้ใช้แก้แผนกตัวเอง ไม่เกิน 100 ตัวอักษร)
7. `amount` ใน API เป็น string ทศนิยม 2 ตำแหน่ง; `updated_at` เทียบที่ระดับมิลลิวินาที (ninja ตัดเวลาที่ส่งออก)
8. การส่งรีวิวต้องมีสิทธิ์ `review` ระดับ USE ขึ้นไป (ไม่มี = 403 จาก reviews); คนที่มีสิทธิ์ documents MANAGE จะยกเลิกเอกสารที่รีวิวอยู่ของคนอื่นได้ก็ต่อเมื่อมี review MANAGE ด้วย
9. `GET /templates` คืนเป็นกลุ่ม `[{category, templates}]`; คนมีสิทธิ์ VIEW อย่างเดียวได้ []; `all=1` ใช้ได้เฉพาะ MANAGE. `GET /templates/{id}`: MANAGE เห็นทุกใบ คนอื่นเห็นเฉพาะที่ใช้งานอยู่หรือที่เอกสารที่ตัวเองเห็นใช้อยู่ ไม่งั้น 404
10. `GET /categories`: รายละเอียดสายรีวิว/กลุ่ม/has_documents เห็นเฉพาะ MANAGE
11. `POST /templates/{id}/test` รับ body `{values:{}}` (ไม่ใส่ก็ได้ ใช้ค่าตัวอย่าง); `GET /templates/{id}/source` ดาวน์โหลดไฟล์แม่แบบ (MANAGE)
12. ลายเซ็นใน Excel สูง 1.2 ซม. เว้นแต่แถวตั้งความสูงไว้ต่ำกว่า
13. ข้อความ `{{ }}` ใน core properties ของไฟล์ (title/author ฯลฯ) ถูกปฏิเสธตอนนำเข้า
14. ชนิดเหตุการณ์ของเอกสารคือ flow / review / edit / download
15. code แม่แบบแปลงเป็นตัวพิมพ์ใหญ่ และต้องตรง `^[A-Z0-9][A-Z0-9._-]{0,19}$`
16. รหัสผิดพลาดเพิ่ม: template_inactive, template_locked, invalid_value, render_failed, template_file_missing, code_invalid, category_not_found, group_not_found, route_not_found, route_inactive
17. หัวเรื่องที่ส่งไป reviews ตัดที่ 200 ตัวอักษร
18. ตัวรับ signal ตรวจด้วยว่า ReviewRequest อยู่ในสถานะที่ signal บอกจริงๆ (กันสัญญาณมาช้าหลังส่งใหม่/จบแล้ว) นอกเหนือจากเช็กสถานะเอกสาร
19. ตัวอย่างเทมเพลตอยู่ที่ `frontend/assets/examples/` สร้างจาก `documents/examples.py` (ใบบันทึกข้อความสำหรับ demo เท่านั้น)
