# หมวดรีวิวเอกสาร (`reviews`, module key `review`)

ระบบกลางสำหรับส่งเอกสารให้หลายคนรีวิว/อนุมัติต่อกันเป็นขั้น และรู้ว่าค้างที่ใคร
ใช้ได้ทั้งการอัปโหลดไฟล์ส่งรีวิวตรงๆ และให้หมวดอื่น (เช่น `documents`) ส่งรายการของตัวเองเข้ามา

เอกสารนี้คือสเปกของหมวด อ่านคู่กับ `docs/ARCHITECTURE.md` ถ้าโค้ดต้องต่างจากนี้ ให้แก้เอกสารนี้ด้วยพร้อมเหตุผล

## 1. ระดับสิทธิ์ (ModuleAccess ของ `review`)

| ระดับ | ทำอะไรได้ |
|---|---|
| ไม่มี | ไม่เห็นหมวดนี้ |
| VIEW | เปิดหมวดได้ เห็นเฉพาะเรื่องที่ตัวเอง **เกี่ยวข้อง** ตัดสิน/คอมเมนต์เรื่องที่ตัวเองเป็นผู้รีวิว ตั้งคนทำแทนของตัวเอง (เหมาะกับผู้บริหารที่มีหน้าที่อนุมัติอย่างเดียว) |
| USE | + ส่งเรื่องใหม่ ส่งเวอร์ชันใหม่ ยกเลิกเรื่องของตัวเอง |
| MANAGE | + เห็นทุกเรื่อง ยกเลิกเรื่องใดก็ได้ เปลี่ยนผู้รีวิวที่ค้าง จัดการสายรีวิว ตั้งคนทำแทนให้คนอื่น |

**เกี่ยวข้อง** = เป็นผู้ส่ง, เป็นผู้รีวิวในขั้นใดก็ได้ของเรื่องนั้น, หรือเป็นคนทำแทน (delegate) ของผู้รีวิวคนใดในเรื่องนั้นที่มีการมอบหมาย **มีผลวันนี้**

- คนที่ไม่เกี่ยวข้องและไม่ใช่ MANAGE เปิดรายละเอียด → **404** `not_found` (ไม่บอกว่ามีเลขนี้อยู่)
- ไฟล์แนบของเรื่องเปิดผ่าน `/api/files/{id}` ได้เฉพาะคนที่เห็นเรื่องนั้น (ดูข้อ 7)
- ผู้รีวิวทุกคนต้องมีสิทธิ์ `review` อย่างน้อย VIEW และเป็นผู้ใช้ที่ active

## 2. Model (`reviews/models.py`)

```
ReviewRoute ──< RouteStep             แม่แบบ เช่น "ขออนุมัติซื้อ/เบิกเงิน" = หัวหน้างาน → ฝ่ายบัญชี → ผู้จัดการ
     │
     ▼ (คัดลอกตอนส่ง แก้แม่แบบทีหลังไม่กระทบเรื่องที่ส่งไปแล้ว)
ReviewRequest ──< ReviewStep ──< ReviewAssignment   หนึ่งแถวต่อผู้รีวิวหนึ่งคนต่อขั้น
     └──< ReviewEvent                               ไทม์ไลน์ + คอมเมนต์
ReviewDelegate                                      ช่วงวันที่ให้ B ตัดสินแทน A
```

- `StepRule`: `all` (ต้องผ่านทุกคน), `any` (คนใดคนหนึ่งพอ)
- **ReviewRoute**: `name` (unique, ≤120), `description`, `is_active` (ปิดแทนการลบ)
- **RouteStep**: `route`, `order` (unique ต่อ route), `name` (≤80), `rule`, `reviewers` (M2M user), `reviewer_group` (FK Group, null) — ต้องมีอย่างน้อยอย่างใดอย่างหนึ่ง
- **ReviewRequest**:
  `number` (unique, `RV-{yy}{mm}-{seq:4}` จาก `core.services.next_document_number("RV")`),
  `title` (≤200), `description`, `route` (FK PROTECT, null = ส่งแบบกำหนดขั้นเอง),
  `submitter` (FK PROTECT), `status` (`in_review` | `changes` | `approved` | `rejected` | `cancelled`, db_index),
  `current_step` (order ของขั้นที่กำลังรอ), `version` (เริ่ม 1), `due_date` (null),
  `source_module` (≤40, blank), `source_type`/`source_id`/`source` (GenericForeignKey, null),
  `created_at`, `updated_at`, `finished_at`, `attachments = GenericRelation(Attachment)`
  - property `is_active` (in_review/changes), `is_overdue` (มี due_date < วันนี้ และยัง active)
  - `get_absolute_url()` → `/reviews/request.html?no=<number>`
- **ReviewStep**: `request`, `order`, `name`, `rule`, `status` (`waiting` | `active` | `done` | `skipped`), `started_at`, `finished_at`
- **ReviewAssignment**: `step`, `reviewer` (PROTECT), `decision` (`pending` | `approved` | `changes` | `rejected` | `not_needed`, db_index),
  `decided_by` (FK null — คนที่กดจริง อาจเป็นคนทำแทน), `decided_at`, `version_seen`, `comment`, `last_reminded_at` (null)
  - unique (step, reviewer)
- **ReviewEvent**: `request`, `actor` (SET_NULL), `kind`, `code` (≤40), `params` (JSON), `version`, `note`, `created_at` — เหมือน `TicketEvent` ใน maintenance
- **ReviewDelegate**: `user` (เจ้าของงาน), `delegate` (คนทำแทน), `start_date`, `end_date` (รวมวันสุดท้าย), `note` (≤200), `created_by`, `created_at`, `cancelled_at` (null)
  - property `is_effective(on=today)` = ไม่ถูกยกเลิก และ start ≤ วันนั้น ≤ end
- ไฟล์แนบทั้งหมดผูกกับ `ReviewRequest` ด้วย `core.services.save_attachments(..., module="review")`
  `kind` = `v1`, `v2`, ... สำหรับไฟล์ของแต่ละเวอร์ชัน และ `comment` สำหรับไฟล์ในคอมเมนต์

## 3. Flow และกฎ (`reviews/services.py`)

ทุกฟังก์ชันที่เปลี่ยนสถานะเรื่องทำใน `transaction.atomic()` และล็อกแถวด้วย `select_for_update()` ก่อนเช็ก (กันสองคนกดพร้อมกันแล้วขั้นเลื่อนสองครั้ง)

### ส่งเรื่อง — `submit(user, *, title, description="", due_date=None, route=None, steps=None, files=(), source=None, source_module="")`
- ต้องมี USE, เลือกอย่างใดอย่างหนึ่ง: `route` (ต้อง active) หรือ `steps` = `[{"name", "rule", "reviewer_ids": [...], "group_id": null}]` (1–10 ขั้น)
- คัดลอกขั้นเป็น `ReviewStep` + `ReviewAssignment` ตอนนี้เลย: รวม reviewers + สมาชิกของ group แล้ว **ตัด** คนที่ inactive, คนที่ไม่มีสิทธิ์ review ≥ VIEW, และตัวผู้ส่งเอง
  - steps ที่กำหนดเองแล้วเลือกตัวเองเป็นผู้รีวิว → error `cannot_review_own` (field `steps`)
  - ขั้นที่เหลือผู้รีวิว 0 คน → สถานะ `skipped` + event `step_skipped` (เช่น หัวหน้าส่งเรื่องเองผ่านสายที่ขั้นแรกคือตัวเขา)
  - ถ้าทุกขั้นถูกข้าม → error `no_reviewers`
- ไฟล์ → `kind="v1"`, event `submitted`, เริ่มขั้นแรกที่ไม่ skipped (ดู "เริ่มขั้น")
- `source` ใส่ได้เฉพาะเรียกจากโค้ดหมวดอื่น (API ไม่รับ)

### เริ่มขั้น (ภายใน)
- step → `active`, `started_at`, `request.current_step = order`, event `step_started`
- แจ้งเตือน `review.your_turn` ถึงผู้รีวิวทุกคนที่ยัง pending ในขั้นนั้น และ `review.your_turn_delegate` ถึงคนทำแทนที่มีผลวันนี้ของแต่ละคน

### ตัดสิน — `decide(user, request, *, decision, comment="", version, on_behalf_of=None)`
- `decision` ∈ `approve` | `changes` | `reject`; `changes` และ `reject` ต้องมี comment → error `comment_required` (field `comment`)
- เรื่องต้อง `in_review` และ `version` ต้องเท่ากับ `request.version` ไม่งั้น → `Conflict("status_changed")` (409) — กันกรณีผู้ส่งเพิ่งส่งเวอร์ชันใหม่ระหว่างที่ผู้รีวิวเปิดหน้าค้างไว้
- หาว่า user ตัดสินแทนใคร (ในขั้นที่ active เท่านั้น):
  - ถ้า user มี assignment pending **ของตัวเอง** ในขั้นนี้ → ตัดสินได้เฉพาะอันนั้นก่อน (ส่ง `on_behalf_of` เป็นคนอื่นไม่ได้ → error `decide_own_first`, field `on_behalf_of`; กัน deadlock ในขั้น `all` เพราะ 1 คน 1 เสียง) และ `turn_options` / `decide` ในหน้าเว็บจะเสนอเฉพาะอันของตัวเอง; ตัดสินของตัวเองแล้วจึงไม่ทำแทนใครต่อในขั้นเดียวกันได้ (หนึ่งเสียง)
  - ถ้า user ไม่มีของตัวเอง และ `on_behalf_of` = id ของ reviewer ที่ user เป็นคนทำแทนที่มีผลวันนี้ และ assignment นั้น pending → ใช้อันนั้น
  - ถ้า `on_behalf_of` ว่าง (ไม่มีของตัวเอง) แต่ทำแทนได้ **คนเดียว** → ใช้อันนั้น; ได้หลายคน → error `choose_on_behalf`
  - ไม่เข้ากรณีใดเลย: ถ้า user ไม่เกี่ยวกับขั้นนี้เลย → `PermissionDenied`; ถ้าเคยเกี่ยวแต่ตัดสินไปแล้ว/ขั้นเปลี่ยน → `Conflict("status_changed")`
- **หนึ่งคนหนึ่งเสียงต่อขั้น:** ถ้าในขั้นนี้มี assignment ที่ `decided_by = user` แล้ว → error `already_decided` (กันคนเดียวกดอนุมัติทั้งในนามตัวเองและในนามคนที่ตนทำแทน ในขั้นที่ต้องผ่านทุกคน)
- **ห้ามรีวิวเรื่องตัวเอง:** user เป็นผู้ส่งเรื่องนี้ → `PermissionDenied` (เกิดได้กรณีผู้ส่งเป็นคนทำแทนของผู้รีวิว)
- บันทึก `decision`, `decided_by=user`, `decided_at`, `version_seen=request.version`, `comment` + event `approved`/`changes`/`rejected` (params มี `on_behalf_of` ชื่อเจ้าของงาน ถ้าทำแทน)
- ผล:
  - **approve**: ขั้น `all` ครบทุกคน หรือ ขั้น `any` (assignment ที่เหลือใน step → `not_needed`) → ขั้น `done` + event `step_passed` + แจ้งผู้ส่ง `review.step_passed` → เริ่มขั้นถัดไปที่ไม่ skipped; ไม่มีแล้ว → เรื่อง `approved`, `finished_at`, event `finished`, แจ้งผู้ส่ง `review.approved`, ส่ง signal `review_finished(outcome="approved")`
  - **changes**: เรื่อง → `changes`, แจ้งผู้ส่ง `review.changes`, signal `changes_requested(request, by, comment)`
  - **reject**: เรื่อง → `rejected` (จบ), `finished_at`, assignment pending ที่เหลือทั้งเรื่อง → `not_needed`, แจ้งผู้ส่ง `review.rejected`, signal `review_finished(outcome="rejected")`

### ส่งเวอร์ชันใหม่ — `resubmit(user, request, *, note="", files=(), version)`
- เฉพาะผู้ส่ง (USE) ตอนเรื่องเป็น `changes`; `version` ต้องตรง (409 ถ้าไม่ตรง); ต้องมี note หรือไฟล์อย่างน้อยอย่างหนึ่ง → error `resubmit_empty`
- `version += 1`, ไฟล์ `kind="v{version}"`, เรื่อง → `in_review`, event `resubmitted`
- **เดินต่อจากขั้นที่ส่งกลับ:** ขั้นที่ผ่านไปแล้วคงผลไว้ ส่วน assignment ทุกอันในขั้นปัจจุบัน (รวมคนที่เคยอนุมัติเวอร์ชันเก่าในขั้นนี้) → `pending` ใหม่ ล้าง decided_* แล้วแจ้งเตือน `review.resubmitted` ถึงผู้รีวิวขั้นนี้ (+ คนทำแทน)

### ยกเลิก — `cancel(user, request, *, note="")`
- ผู้ส่ง (USE) หรือ MANAGE ตอนเรื่อง active → `cancelled`, `finished_at`, pending → `not_needed`, event `cancelled`, แจ้งผู้รีวิวขั้นปัจจุบัน `review.cancelled`, signal `review_finished(outcome="cancelled")`

### คอมเมนต์ — `comment(user, request, *, text="", files=())`
- ทุกคนที่เห็นเรื่องได้ ตอนเรื่อง active หรือจบแล้วก็ได้; ต้องมีข้อความหรือไฟล์ → error `comment_empty`
- ไฟล์ `kind="comment"`, event `comment`, แจ้ง `review.comment` ถึงผู้ส่ง + ผู้รีวิวขั้นปัจจุบัน (ยกเว้นคนพิมพ์)

### เปลี่ยนผู้รีวิว — `replace_reviewer(user, assignment, new_user)` (MANAGE)
- ใช้กับ assignment ที่ `pending` ในขั้นที่ active หรือ waiting (เช่นคนลาออก) ผู้ใช้ใหม่ต้องผ่านเงื่อนไขผู้รีวิว ไม่ใช่ผู้ส่ง และยังไม่อยู่ในขั้นนั้น → error `reviewer_not_allowed` / `reviewer_in_step`
- event `reassigned`, ถ้าขั้น active แจ้ง `review.your_turn` ถึงคนใหม่

### สายรีวิว — `create_route(user, data)`, `update_route(user, route, data)` (MANAGE)
- `steps` ส่งมาทั้งชุดทุกครั้ง (แทนที่ของเดิม) 1–10 ขั้น, ชื่อขั้นต้องมี, ต้องมี reviewer หรือ group, reviewer ต้องมีสิทธิ์ review ≥ VIEW → errors `required`, `too_long`, `step_no_reviewers`, `reviewer_not_allowed`, `name_taken`, `too_many_steps`
- ไม่มีการลบ ใช้ `is_active=false`

### คนทำแทน — `create_delegation(user, *, delegate, start_date, end_date, note="", for_user=None)`, `cancel_delegation(user, delegation)`
- ทุกคนที่มี VIEW ตั้งของตัวเองได้; `for_user` ใช้ได้เฉพาะ MANAGE
- กฎ: ทำแทนตัวเองไม่ได้ (`delegate_self`), delegate ต้องมีสิทธิ์ review ≥ VIEW (`reviewer_not_allowed`), `end_date ≥ start_date` (`invalid_range`), ยาวไม่เกิน 90 วัน (`range_too_long`), `end_date ≥ วันนี้` (`in_past`), ห้ามซ้อนช่วงกับอันที่ยังไม่ยกเลิกของ user คนเดียวกัน (`delegation_overlap`)
- **ไม่ต่อทอด:** B ทำแทน A ได้ แต่ถ้า B มอบต่อให้ C, C ทำแทน A ไม่ได้
- แจ้ง `review.delegated` ถึง delegate; ยกเลิกได้โดยเจ้าของ, คนสร้าง หรือ MANAGE → แจ้ง `review.delegation_cancelled`
- audit ทุกครั้ง

### อื่นๆ
- `can_view(user, request) -> bool`, `action_keys(user, request) -> list[str]` (คีย์: `decide`, `resubmit`, `cancel`, `comment`, `replace`), `turn_options(user, request) -> list[dict]` = ตัวเลือกการตัดสินของ user ในขั้นปัจจุบัน `[{"assignment_id", "on_behalf_of": null | {"id", "name"}}]`
- ทุกการเขียนเรียก `core.services.audit(...)` (submit, decide, resubmit, cancel, replace, route create/update, delegation create/cancel)
- error ใช้ `ValidationError(msg, code=..., params={"field": ...})`, `Conflict`, `PermissionDenied` ตาม ARCHITECTURE ข้อ 4
- `reviews/signals.py`: `review_finished = Signal()` (kwargs: `request`, `outcome`), `changes_requested = Signal()` (kwargs: `request`, `by`, `comment`) — ส่งหลัง commit (`transaction.on_commit`)

## 4. API (`/api/reviews`, ทุกตัวมี `@require_level`)

| method + path | ระดับ | หมายเหตุ |
|---|---|---|
| GET `/dashboard` | VIEW | `{to_me, mine_active, mine_changes, overdue, approved_this_month, stuck: [...]}` — `stuck` (10 เรื่องที่ค้างนานสุด) เฉพาะ MANAGE, คนอื่นได้ `[]` |
| GET `/requests` | VIEW | `box` = `to_me` (ค่าเริ่ม) \| `mine` \| `involved` \| `all` (MANAGE, ไม่งั้น 403), `status`, `q` (เลข/เรื่อง/ชื่อผู้ส่ง), `route`, `overdue=1`, `page`, `size` |
| POST `/requests` | USE | multipart: `title`, `description`, `due_date`, `route_id` หรือ `steps` (JSON string), `files` (หลายไฟล์) → 201 detail |
| GET `/requests/{number}` | VIEW | 404 ถ้าไม่เกี่ยวข้อง |
| POST `/requests/{number}/decide` | VIEW | JSON `{decision, comment, version, on_behalf_of}` |
| POST `/requests/{number}/resubmit` | USE | multipart `note`, `version`, `files` |
| POST `/requests/{number}/cancel` | USE | JSON `{note}` (MANAGE ยกเลิกของคนอื่นได้) |
| POST `/requests/{number}/comments` | VIEW | multipart `text`, `files` |
| POST `/requests/{number}/assignments/{id}/replace` | MANAGE | JSON `{user_id}` |
| GET `/routes` | VIEW | USE ขึ้นไปเห็นที่ active (ไว้เลือกตอนส่ง); MANAGE ได้ทุกอันเมื่อส่ง `all=1` |
| POST `/routes`, GET/PATCH `/routes/{id}` | MANAGE (GET = VIEW) | `steps` ทั้งชุด |
| GET `/people?q=` | VIEW | ผู้ใช้ active ที่มีสิทธิ์ review ≥ VIEW (ไว้เลือกผู้รีวิว/คนทำแทน) สูงสุด 50 |
| GET `/groups` | USE | กลุ่มทั้งหมด `{id, name, member_count}` |
| GET `/delegations` | VIEW | `scope` = `mine` (ค่าเริ่ม: ที่ฉันมอบ + ที่ฉันได้รับ) \| `all` (MANAGE) |
| POST `/delegations` | VIEW | `{delegate_id, start_date, end_date, note, user_id}` (`user_id` = MANAGE เท่านั้น) |
| POST `/delegations/{id}/cancel` | VIEW | เจ้าของ/คนสร้าง/MANAGE |

**รายการ (list item):** `number, title, status, submitter{id,name}, route{id,name}|null, current_step{order,name}|null, waiting_on: [names], waiting_since (ISO, เวลาที่ขั้นปัจจุบันเริ่ม), due_date, is_overdue, version, created_at, updated_at, my_turn (bool รวมทำแทน)`

**รายละเอียด:** ทุกอย่างในรายการ + `description, finished_at, source{module, label, url}|null, steps: [{order, name, rule, status, started_at, finished_at, assignments: [{id, reviewer{id,name}, decision, decided_by{id,name}|null, decided_at, version_seen, comment}]}], versions: [{version, note, created_at, files:[...]}] (ใหม่สุดก่อน), comment_files, events: [{kind, code, params, actor, note, version, created_at}], actions: [...], turn_options: [...]`

ไฟล์ใช้ schema เดียวกับ maintenance (`id, name, size, url, is_image`)

## 5. งานของฉัน (`reviews/work.py`)

- `to_review` (tone attention): เรื่องที่รอฉันตัดสินตอนนี้ รวมที่ทำแทนคนอื่น (item มี `on_behalf_of`)
- `changes_needed` (tone danger): เรื่องของฉันที่ถูกส่งกลับให้แก้
- `my_waiting` (tone info): เรื่องของฉันที่ยังรอรีวิว พร้อม "ค้างที่ใคร กี่วัน"
- `stuck` (MANAGE เท่านั้น, tone danger): ผู้รีวิวที่ค้างเกิน `WORKHUB_REVIEW_REMIND_DAYS` วัน

item: `number, title, status, current_step, waiting_on, waiting_days, due_date, is_overdue, on_behalf_of, url`

## 6. งานตามเวลา (`reviews/jobs.py`)

- `reviews.remind` ทุก 60 นาที: assignment ที่ pending ในขั้น active ซึ่งขั้นเริ่มมาแล้ว ≥ `WORKHUB_REVIEW_REMIND_DAYS` วัน (ค่าเริ่ม 2, ตั้งใน `.env`) และ `last_reminded_at` ว่างหรือเกิน 24 ชม. → แจ้ง `review.reminder` ถึงผู้รีวิว + คนทำแทนที่มีผล แล้วอัปเดต `last_reminded_at`

## 7. แก้ใน core (ห้าม import reviews)

- `core.registry.ModuleSpec` เพิ่ม `can_view_object: Callable[[user, obj], bool] | None = None`
- `/api/files/{id}`: หลังเช็กระดับหมวดแล้ว ถ้าหมวดของไฟล์มี `can_view_object` ให้เรียกกับ `att.content_object` ถ้าได้ False → 403
- ย้ายการ register `review` จากรายการ "เร็วๆ นี้" ใน `core/apps.py` ไปไว้ที่ `reviews/apps.py` (`frontend_path="/reviews/"`, `my_work`, `work_item`, `can_view_object=services.can_view`)

## 8. แจ้งเตือน (`code` → key `notifications.<code>` ฝั่งหน้าเว็บ)

`review.your_turn`, `review.your_turn_delegate` (params `on_behalf_of`), `review.step_passed` (params `step`, `next_step`), `review.approved`, `review.changes`, `review.rejected`, `review.resubmitted`, `review.cancelled`, `review.comment`, `review.reminder` (params `days`), `review.delegated` (params `user`, `start`, `end`), `review.delegation_cancelled`
ทุกตัวมี params `number`, `title` และ url → `/reviews/request.html?no=...` (delegation → `/reviews/delegations.html`)

## 9. ข้อมูลตัวอย่าง (`seed_demo`)

- กลุ่มใหม่ `ฝ่ายบัญชี` + ผู้ใช้ `nok` (นก บัญชีดี), `kanya` (กัญญา ตัวเลขแม่น)
- สิทธิ์ review: ฝ่ายผลิต USE, ช่างซ่อมบำรุง USE, หัวหน้าซ่อมบำรุง USE, ฝ่ายบัญชี USE, ผู้บริหาร MANAGE, จอแสดงผล ไม่มี
- สาย `ขออนุมัติซื้อ/เบิกเงิน`: หัวหน้างาน (all: prasert) → ฝ่ายบัญชี (any: กลุ่มฝ่ายบัญชี) → ผู้จัดการ (all: wipa)
- สาย `เอกสารทั่วไป`: หัวหน้างาน (all: prasert)
- เรื่องตัวอย่างครบทุกสถานะ (ย้อนเวลาให้ดูสมจริง): รอ prasert, ค้างที่ฝ่ายบัญชี 4 วัน, ถูกส่งกลับแก้, ส่งเวอร์ชัน 2 แล้ว, อนุมัติแล้ว, ไม่อนุมัติ, ยกเลิก
- คนทำแทน: wipa มอบให้ prasert ช่วงสัปดาห์หน้า
- ไฟล์ตัวอย่างสร้างในโค้ด (PDF/PNG เล็กๆ) ห้ามใส่ไฟล์จริงของใคร

## 10. รายละเอียดที่ตกลงตอนลงมือทำ (เพิ่มจากสเปกข้างบน ไม่ขัดกับมัน)

**Model / flow**
- `ReviewEvent.kind` มี 4 ค่า: `flow` (submitted, step_started, step_skipped, step_passed, finished, resubmitted, cancelled), `decision` (approved, changes, rejected), `comment`, `admin` (reassigned) — ความหมายจริงอยู่ที่ `code` + `params`
- `RouteStep.reviewer_group` เป็น `PROTECT` (ลบกลุ่มที่ยังอยู่ในสายไม่ได้ กันขั้นอนุมัติถูกข้ามเงียบๆ)
- ส่งเวอร์ชันใหม่ (`resubmit`) ตั้ง `step.started_at` ใหม่ → `waiting_since` และนาฬิกาเตือนเริ่มนับใหม่
- เรื่องที่ `rejected` / `cancelled` จบแล้วขั้นที่ค้างอยู่ยังเป็น `active` (ไม่เปลี่ยนสถานะขั้น) ให้ดูจากสถานะเรื่อง; `current_step` ใน API เป็น `null` เมื่อเรื่องไม่ active และ `waiting_on` ว่างเมื่อสถานะไม่ใช่ `in_review`
- ลำดับตรวจใน `decide`: ไม่มีสิทธิ์ / เป็นผู้ส่ง / ไม่เกี่ยวข้องเลย → 403 · สถานะหรือ version เปลี่ยน → 409 · ค่าที่ส่งมาไม่ถูก (`invalid_choice`, `comment_required`) → 400 · แล้วค่อยหา assignment (`choose_on_behalf`, `already_decided`)
- เลือกตัดสินแทนด้วย `on_behalf_of` = id ของตัวเองได้ (หมายถึงของตัวเอง); ผู้ที่กดไปแล้วในขั้นนั้นจะไม่มี `turn_options` และไม่เห็นปุ่ม `decide`
- ขั้น `any` ที่ผ่านแล้ว คนที่ช้ากว่าได้ 409 (`status_changed`) ไม่ใช่ 403
- `reminder` ส่งเฉพาะเรื่อง `in_review` (เรื่องที่ถูกส่งกลับ ผู้ส่งต้องเป็นฝ่ายขยับ)
- สัญญาณ `review_finished` / `changes_requested` ส่งด้วย `send_robust` หลัง commit: receiver พังแล้ว log แต่การกดของผู้ใช้ไม่พัง
- service รับ HTTP request สำหรับ audit ผ่าน keyword `http_request=` (ชื่อ `request` ใช้กับ ReviewRequest)

**Error code เพิ่ม** (field ในวงเล็บ): `route_or_steps_required` (route), `route_inactive` (route), `route_not_found` (route_id, API), `invalid_steps` (steps), `group_not_found` (steps), `invalid_choice` (decision / box / status / scope / rule ใน steps), `resubmit_empty` (note), `user_not_found` (user_id / delegate_id)

**API**
- `GET /routes`: ระดับ VIEW ได้รายการว่าง (ไม่ได้ส่งเรื่อง); `all=1` มีผลเฉพาะ MANAGE; `GET /routes/{id}` ของสายที่ปิดอยู่ → 404 สำหรับคนที่ไม่ใช่ MANAGE
- `GET /groups` เพิ่ม `reviewer_count` (จำนวนสมาชิก active ที่มีสิทธิ์ review ≥ VIEW) ข้าง `member_count`
- `GET /people` คืน `{id, name, username}`
- `GET /delegations`: ไม่แบ่งหน้า; ค่าเริ่มต้นเฉพาะที่ยังไม่ยกเลิกและยังไม่หมดอายุ, `past=1` เอาที่จบแล้ว/ยกเลิกด้วย; แต่ละรายการมี `status` (`active|upcoming|ended|cancelled`), `is_effective`, `actions` (`["cancel"]`)
- `POST /delegations/{id}/cancel` โดยคนที่ไม่ใช่เจ้าของ/ผู้สร้าง/คนทำแทน/MANAGE → 404 (คนทำแทนเองยกเลิกไม่ได้ → 403)
- event ใน detail: `actor` เป็นชื่อ (string) เหมือน maintenance; event `comment` มี `params.file_ids` ชี้ไปที่ `comment_files`
- `box=to_me` ไม่รวมเรื่องที่ผู้ใช้โหวตไปแล้วในขั้นนั้น (ตัดสินซ้ำไม่ได้) เรียงเก่าสุดก่อน; ที่เหลือเรียงตาม `updated_at` ล่าสุดก่อน
- ถ้าเรียก endpoint ที่ body ผิดรูป (เช่นขาด `version`) ก่อนเช็กสิทธิ์ ninja ตอบ 422 ก่อน decorator ระดับหมวด (ผู้ไม่ได้ login ได้ 401 เสมอ)

**แจ้งเตือน**
- `review.delegated` / `review.delegation_cancelled` ไม่มี `number`/`title` (ไม่ผูกกับเรื่อง) มี `user` (+ `start`, `end`); ที่เหลือมี `number`, `title`, `actor` (ชื่อผู้กด) และ params เฉพาะตาม docstring ใน `reviews/services.py`
- ผู้ส่งไม่ได้รับ `review.step_passed` ของขั้นสุดท้าย (ได้ `review.approved` แทน)
