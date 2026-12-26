"""
python manage.py seed_demo            # add demo groups, users, machines, tickets, review requests
python manage.py seed_demo --reset    # wipe tickets/machines/review requests/notifications first
                                      # (only with DJANGO_DEBUG=1, or add --i-know on purpose)

For trying the system only. Every demo user gets the same password, printed at
the end. Do not run this on the real server.
"""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from core.models import AuditLog, DocumentCounter, Level, ModuleAccess, Notification
from documents import demo as documents_demo
from documents.models import Document
from maintenance import services
from maintenance.models import MODULE, LogSheetHeading, Machine, Ticket, TicketEvent
from reviews import demo as reviews_demo
from reviews.models import ReviewRequest, ReviewRoute

PASSWORD = "demo1234"

GROUPS = {
    "ฝ่ายผลิต": Level.USE,
    "ช่างซ่อมบำรุง": Level.USE,
    "หัวหน้าซ่อมบำรุง": Level.MANAGE,
    "ผู้บริหาร": Level.VIEW,
    "จอแสดงผล": Level.VIEW,
}

# Groups that only exist for the review module (no maintenance access).
REVIEW_ONLY_GROUPS = ["ฝ่ายบัญชี"]

USERS = [
    # username, first, last, group, staff
    ("somchai", "สมชาย", "ใจดี", "ฝ่ายผลิต", False),
    ("malee", "มาลี", "ศรีสุข", "ฝ่ายผลิต", False),
    ("wichai", "วิชัย", "ช่างเก่ง", "ช่างซ่อมบำรุง", False),
    ("anan", "อนันต์", "มือดี", "ช่างซ่อมบำรุง", False),
    ("prasert", "ประเสริฐ", "หัวหน้าช่าง", "หัวหน้าซ่อมบำรุง", True),
    ("wipa", "วิภา", "ผู้จัดการ", "ผู้บริหาร", False),
    ("nok", "นก", "บัญชีดี", "ฝ่ายบัญชี", False),
    ("kanya", "กัญญา", "ตัวเลขแม่น", "ฝ่ายบัญชี", False),
    ("tv", "จอ", "ห้องช่าง", "จอแสดงผล", False),
]

# A made-up plant that fills liquid medicine into bottles.
MACHINES = [
    ("MIX-01", "ถังผสมยาน้ำ 1,000 ลิตร", "ห้องผสม"),
    ("FIL-02", "เครื่องบรรจุขวด 60 มล.", "ไลน์บรรจุ 1"),
    ("CMP-01", "ปั๊มลม (Air compressor)", "ห้องเครื่อง"),
    ("CNV-03", "สายพานลำเลียงขวด", "ไลน์บรรจุ 1"),
    ("LBL-01", "เครื่องติดฉลาก", "ไลน์บรรจุ 1"),
    ("RO-01", "ระบบน้ำ RO", "ห้องผลิตน้ำ"),
    ("FL-01", "รถโฟล์คลิฟท์ #1", "คลังสินค้า"),
    ("AC-05", "แอร์ห้อง QC", "ห้อง QC"),
    ("GEN-01", "เครื่องปั่นไฟสำรอง", "ลานหลังโรงงาน"),
]

# days_ago, machine (or None), location, title, description, priority, reporter, assignee, path, due_in_days
TICKETS = [
    (13, "CMP-01", "", "ปั๊มลมมีเสียงดังผิดปกติ", "ดังตอนสตาร์ท แล้วค่อยๆ เบาลง", 2, "somchai", "wichai", "closed", None),
    (11, "FL-01", "", "โฟล์คลิฟท์เบรกไม่ค่อยอยู่", "", 3, "malee", "anan", "closed", 2),
    (10, None, "ห้องน้ำชาย ชั้น 2", "ก๊อกน้ำรั่ว", "", 1, "malee", "anan", "closed", None),
    (9, "LBL-01", "", "ฉลากติดเบี้ยวบ่อย", "เบี้ยวทุก 20-30 ขวด ต้องหยุดแกะติดใหม่เอง", 3, "somchai", "wichai", "rejected", 5),
    (8, "FIL-02", "", "หัวบรรจุหยด 2 หัว", "หยดลงสายพานหลังเติมเสร็จ ต้องเช็ดตลอด", 3, "somchai", "wichai", "waiting_parts", 3),
    (6, "AC-05", "", "แอร์ไม่เย็น", "เปิดแล้วมีแต่ลม ห้อง QC ร้อนมาก", 2, "malee", "anan", "done", None),
    (5, "CNV-03", "", "สายพานหย่อน", "", 2, "somchai", "anan", "done", None),
    (4, "GEN-01", "", "ตรวจเช็กเครื่องปั่นไฟก่อนหยุดยาว", "", 1, "malee", None, "cancelled", None),
    (3, "MIX-01", "", "ใบกวนมีเสียงครืด", "ดังตอนเร่งรอบ หยุดแล้วเปิดใหม่ก็ยังดัง", 3, "somchai", "wichai", "in_progress", 1),
    (2, None, "หน้าคลังสินค้า", "ไฟส่องสว่างดับ 3 ดวง", "", 1, "malee", "anan", "accepted", None),
    (1, "RO-01", "", "น้ำ RO ไหลช้ากว่าปกติ", "ถังพักเติมไม่ทันใช้ช่วงบ่าย", 3, "malee", None, "new", None),
    (0, "FIL-02", "", "เครื่องบรรจุหยุด ขึ้น Alarm E-21", "หยุดกลางกะ บรรจุต่อไม่ได้", 4, "somchai", None, "new", 0),
    (0, None, "ห้องประชุมเล็ก", "โปรเจกเตอร์เปิดไม่ติด", "", 1, "malee", None, "new", None),
]

PATHS = {
    "new": [],
    "accepted": ["accept"],
    "in_progress": ["accept", "start"],
    "waiting_parts": ["accept", "start", "wait_parts"],
    "done": ["accept", "start", "complete"],
    "closed": ["accept", "start", "complete", "verify"],
    "rejected": ["accept", "start", "complete", "reject"],
    "cancelled": ["cancel"],
}

NOTES = {
    "wait_parts": "สั่งชุดซีลหัวบรรจุใหม่แล้ว ซัพพลายเออร์บอกได้วันพฤหัส",
    "reject": "ยังเบี้ยวอยู่ ประมาณทุก 50 ขวด ดีขึ้นแต่ยังไม่หาย",
    "cancel": "ฝ่ายวิศวกรรมจะจ้างบริษัทภายนอกตรวจแทน",
}

REPORTS = {
    "CMP-01": {"cause": "สายพานขับหลวม", "action_taken": "ปรับตั้งความตึงสายพาน เปลี่ยนลูกปืน 1 ตัว", "parts_used": "ลูกปืน 6205 x1", "work_minutes": 90, "cost": "1450.00"},
    "FL-01": {"cause": "ผ้าเบรกหมด", "action_taken": "เปลี่ยนผ้าเบรกหน้า ไล่ลมน้ำมันเบรก", "parts_used": "ผ้าเบรก 1 ชุด, น้ำมันเบรก 1 ลิตร", "work_minutes": 120, "cost": "2380.00"},
    None: {"cause": "ซีลยางเสื่อม", "action_taken": "เปลี่ยนซีลก๊อก", "parts_used": "ซีลยาง x2", "work_minutes": 20},
    "LBL-01": {"cause": "เซนเซอร์ตรวจขวดสกปรก", "action_taken": "ทำความสะอาดเซนเซอร์ ปรับระยะไกด์", "parts_used": "", "work_minutes": 45},
    "AC-05": {"cause": "น้ำยาแอร์รั่วที่ข้อต่อ", "action_taken": "เชื่อมรอยรั่ว เติมน้ำยา R32", "parts_used": "น้ำยา R32 1 กก.", "work_minutes": 150, "cost": "1850.00"},
    "CNV-03": {"cause": "ตัวปรับความตึงหลวม", "action_taken": "ปรับความตึง ล็อกน็อตใหม่", "parts_used": "", "work_minutes": 30},
}


# Work recorded after it was done (the machine record sheet).
# days_ago, machine, technician, title, what was done, cost, then: "closed" | "waiting" | "rejected"
AIR_FILTER = "ครบระยะเปลี่ยนไส้กรองปั๊มลม"
RO_FILTER = "ครบระยะเปลี่ยนไส้กรองน้ำ RO"
LOGS = [
    (420, "CMP-01", "wichai", AIR_FILTER, "เปลี่ยนไส้กรองอากาศ 1 ชิ้น\nเปลี่ยนไส้กรองน้ำมัน 1 ชิ้น\nเดินเครื่องทดสอบ ปกติ", "1380.00", "closed"),
    (300, "RO-01", "anan", RO_FILTER, "เปลี่ยนไส้กรอง PP 5 ไมครอน 2 ชิ้น\nเปลี่ยนไส้กรองคาร์บอน 1 ชิ้น", "940.00", "closed"),
    (210, "CMP-01", "anan", AIR_FILTER, "เปลี่ยนไส้กรองอากาศ 1 ชิ้น\nเติมน้ำมันปั๊มลม 2 ลิตร", "1250.00", "closed"),
    (140, "CMP-01", "wichai", "สายพานขับแตกลายงา", "เปลี่ยนสายพาน 1 เส้น\nตั้งความตึงใหม่", "620.00", "closed"),
    (60, "RO-01", "wichai", "ซีลปั๊มน้ำรั่วซึม", "เปลี่ยนแมคคานิคอลซีล 1 ชุด\nตรวจรอยรั่วหลังเดินปั๊ม 30 นาที", "2150.00", "closed"),
    (3, "RO-01", "anan", "เกจวัดแรงดันอ่านค่าค้าง", "เปลี่ยนเกจวัดแรงดัน 1 ตัว", "480.00", "rejected"),
    (1, "CMP-01", "wichai", AIR_FILTER, "เปลี่ยนไส้กรองอากาศ 1 ชิ้น\nถ่ายน้ำในถังลม", None, "waiting"),
]
LOG_REJECT_NOTE = "ยังไม่ได้แนบใบเสร็จค่าเกจ ช่วยแก้ยอดให้ตรงกับใบเสร็จด้วย"


class Command(BaseCommand):
    help = "Create demo data for trying WorkHub (groups, users, machines, repair tickets, review requests)."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="delete tickets, machines, review requests, documents, notifications and the audit log first")
        parser.add_argument("--i-know", dest="i_know", action="store_true", help="allow --reset when DEBUG is off (real server): it erases the audit log")

    def handle(self, *args, reset=False, i_know=False, **options):
        if reset and not (settings.DEBUG or i_know):
            raise CommandError(
                "--reset deletes tickets, review requests, documents and the whole audit log. "
                "It only runs with DJANGO_DEBUG=1, or add --i-know if you really mean it on this server."
            )
        self._seed(reset)

    @transaction.atomic
    def _seed(self, reset):
        User = get_user_model()
        if reset:
            TicketEvent.objects.all().delete()
            for t in Ticket.objects.all():
                t.attachments.all().delete()
            Ticket.objects.all().delete()
            Machine.objects.all().delete()
            LogSheetHeading.objects.all().delete()
            documents_demo.reset()  # first: documents point at categories, which point at review routes
            reviews_demo.reset()
            Notification.objects.all().delete()
            AuditLog.objects.all().delete()
            DocumentCounter.objects.filter(key__startswith="MR-").delete()
        seed_tickets = reset or not Ticket.objects.exists()
        seed_reviews = reset or not ReviewRequest.objects.exists()
        seed_documents = reset or not Document.objects.exists()
        if not (seed_tickets or seed_reviews or seed_documents):
            self.stdout.write(self.style.WARNING("มีข้อมูลตัวอย่างอยู่แล้ว ไม่สร้างซ้ำ (ใช้ --reset ถ้าต้องการล้างแล้วสร้างใหม่)"))
            return

        groups = {}
        for name, level in GROUPS.items():
            g, _ = Group.objects.get_or_create(name=name)
            ModuleAccess.objects.update_or_create(group=g, module=MODULE, defaults={"level": level})
            groups[name] = g
        for name in REVIEW_ONLY_GROUPS:
            groups[name], _ = Group.objects.get_or_create(name=name)

        if not User.objects.filter(username="admin").exists():
            User.objects.create_superuser("admin", "", PASSWORD, first_name="ผู้ดูแลระบบ")
        users = {}
        for username, first, last, group, staff in USERS:
            u, created = User.objects.get_or_create(
                username=username, defaults={"first_name": first, "last_name": last, "is_staff": staff}
            )
            if created:
                u.set_password(PASSWORD)
                u.save()
            u.groups.add(groups[group])
            users[username] = u
        if users["prasert"].is_staff:
            # Chief technician may manage users/groups in the admin.
            from django.contrib.auth.models import Permission

            perms = Permission.objects.filter(
                content_type__app_label__in=["auth", "core", "maintenance", "reviews", "documents"],
                codename__regex=r"^(view|add|change)_",
            )
            users["prasert"].user_permissions.add(*perms)

        if seed_tickets:
            machines = {}
            for code, name, location in MACHINES:
                m, _ = Machine.objects.get_or_create(code=code, defaults={"name": name, "location": location})
                machines[code] = m

            now = timezone.now()
            for days_ago, mcode, location, title, desc, prio, reporter, assignee, path, due_in in TICKETS:
                started = timezone.now()
                created_at = now - timedelta(days=days_ago, hours=2 + (len(title) % 5))
                data = {
                    "title": title,
                    "description": desc,
                    "machine": machines.get(mcode) if mcode else None,
                    "location": location,
                    "priority": prio,
                    "due_date": (timezone.localdate(created_at) + timedelta(days=due_in)) if due_in is not None else None,
                }
                reporter_u = users[reporter]
                t = services.create_ticket(reporter_u, data)
                tech = users[assignee] if assignee else None
                for step in PATHS[path]:
                    actor = reporter_u if step in ("verify", "reject", "cancel") else tech
                    if step == "complete":
                        report = REPORTS.get(mcode, REPORTS[None])
                        services.complete(t, actor, report)
                    else:
                        services.perform(t, actor, step, note=NOTES.get(step, ""))
                if path == "rejected":
                    services.add_comment(t, users["wichai"], "รับทราบครับ จะเข้าไปดูเพิ่มพรุ่งนี้เช้า")

                # Spread the timeline back in time so the demo looks lived-in.
                t.refresh_from_db()
                events = list(t.events.order_by("id"))
                span = timedelta(days=max(days_ago, 0)) * 0.8 or timedelta(hours=1)
                step_gap = span / max(len(events), 1)
                for i, e in enumerate(events):
                    TicketEvent.objects.filter(pk=e.pk).update(created_at=created_at + step_gap * i)
                moments = {
                    "accepted_at": created_at + step_gap * 1 if t.accepted_at else None,
                    "started_at": created_at + step_gap * 2 if t.started_at else None,
                    "done_at": created_at + step_gap * 3 if t.done_at else None,
                    "closed_at": created_at + step_gap * max(len(events) - 1, 1) if t.closed_at else None,
                }
                Ticket.objects.filter(pk=t.pk).update(created_at=created_at, **moments)
                Notification.objects.filter(created_at__gte=started).update(
                    created_at=created_at + step_gap, is_read=days_ago >= 2
                )

            self._seed_logs(users, machines)

        if seed_reviews:
            reviews_demo.seed(users, groups)

        if seed_documents and ReviewRoute.objects.filter(name=reviews_demo.PURCHASE).exists():
            documents_demo.seed(users, groups)  # after the reviews demo: its routes are needed

        self.stdout.write(self.style.SUCCESS("สร้างข้อมูลตัวอย่างแล้ว"))
        self.stdout.write(f"ทุกบัญชีใช้รหัสผ่าน: {PASSWORD}  (เปลี่ยนก่อนใช้งานจริง!)")
        self.stdout.write("  admin    ผู้ดูแลระบบ (ตั้งค่าทุกอย่าง)")
        for username, first, last, group, staff in USERS:
            self.stdout.write(f"  {username:<8} {first} {last} · {group}")

    def _seed_logs(self, users, machines):
        now = timezone.now()
        chief = users["prasert"]
        for days_ago, mcode, tech, title, action_taken, cost, outcome in LOGS:
            started = timezone.now()
            recorded = now - timedelta(days=days_ago, hours=1)
            t = services.log_repair(
                users[tech],
                {
                    "machine": machines[mcode],
                    "location": "",
                    "work_date": timezone.localdate(recorded),
                    "title": title,
                    "action_taken": action_taken,
                    "cost": cost,
                },
            )
            if outcome == "closed":
                services.perform(t, chief, "verify")
            elif outcome == "rejected":
                services.perform(t, chief, "reject", note=LOG_REJECT_NOTE)

            # Move the record, its history and its notifications next to the date of work.
            checked = min(recorded + timedelta(hours=20), now)
            for i, e in enumerate(t.events.order_by("id")):
                TicketEvent.objects.filter(pk=e.pk).update(created_at=checked if i else recorded)
            t.refresh_from_db()
            Ticket.objects.filter(pk=t.pk).update(
                created_at=recorded,
                done_at=recorded if t.done_at else None,
                closed_at=checked if t.closed_at else None,
            )
            Notification.objects.filter(created_at__gte=started).update(created_at=recorded, is_read=days_ago >= 2)
