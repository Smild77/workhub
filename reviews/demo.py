"""
Demo data for the review module (called by `manage.py seed_demo`): two routes,
requests in every state with a believable history, and one delegation.
Everything is created through the services (so the rules are exercised), then
the timestamps are moved back in time. The sample files are generated here -
tiny, and never somebody's real document.
"""

from __future__ import annotations

import io
from datetime import timedelta

from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image, ImageDraw

from core.models import Attachment, DocumentCounter, Level, ModuleAccess, Notification
from core.permissions import clear_cache

from . import services
from .models import (
    MODULE,
    ReviewAssignment,
    ReviewDelegate,
    ReviewEvent,
    ReviewRequest,
    ReviewRoute,
    ReviewStep,
)

# Review access per group (ModuleAccess for "review"). "จอแสดงผล" gets none.
GROUP_LEVELS = {
    "ฝ่ายผลิต": Level.USE,
    "ช่างซ่อมบำรุง": Level.USE,
    "หัวหน้าซ่อมบำรุง": Level.USE,
    "ฝ่ายบัญชี": Level.USE,
    "ผู้บริหาร": Level.MANAGE,
}
NO_ACCESS_GROUPS = ["จอแสดงผล"]

PURCHASE = "ขออนุมัติซื้อ/เบิกเงิน"
GENERAL = "เอกสารทั่วไป"


# --- Sample files -------------------------------------------------------------------------------


def sample_pdf(title: str) -> SimpleUploadedFile:
    """A one-page PDF with a line of ASCII text (valid, about 600 bytes)."""
    text = title.replace("\\", "").replace("(", "").replace(")", "")
    stream = f"BT /F1 14 Tf 20 100 Td ({text}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 144] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return SimpleUploadedFile(f"{title.lower().replace(' ', '-')}.pdf", bytes(out), content_type="application/pdf")


def sample_png(label: str) -> SimpleUploadedFile:
    img = Image.new("RGB", (320, 200), (238, 243, 250))
    draw = ImageDraw.Draw(img)
    draw.rectangle([10, 10, 309, 189], outline=(60, 100, 170), width=3)
    draw.text((24, 90), label, fill=(30, 60, 120))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return SimpleUploadedFile(f"{label.lower().replace(' ', '-')}.png", buf.getvalue(), content_type="image/png")


# --- Reset / access ---------------------------------------------------------------------------------


def reset() -> None:
    """Delete every review request, route and delegation (and their files' rows)."""
    ct = ContentType.objects.get_for_model(ReviewRequest)
    Attachment.objects.filter(content_type=ct).delete()
    ReviewEvent.objects.all().delete()
    ReviewRequest.objects.all().delete()  # steps and assignments go with them
    ReviewDelegate.objects.all().delete()
    ReviewRoute.objects.all().delete()  # steps of the routes go with them
    DocumentCounter.objects.filter(key__startswith="RV-").delete()


def grant_access(groups: dict) -> None:
    for name, level in GROUP_LEVELS.items():
        ModuleAccess.objects.update_or_create(group=groups[name], module=MODULE, defaults={"level": level})
    ModuleAccess.objects.filter(module=MODULE, group__name__in=NO_ACCESS_GROUPS).delete()


# --- Back-dating --------------------------------------------------------------------------------------


def _backdate(review: ReviewRequest, first_days_ago: float, last_days_ago: float, since) -> None:
    """Spread the request's events evenly from `first_days_ago` to `last_days_ago`
    and move steps, decisions, files and notifications to match."""
    now = timezone.now()
    events = list(review.events.order_by("id"))
    start = now - timedelta(days=first_days_ago, hours=2)
    end = now - timedelta(days=last_days_ago, minutes=5)
    count = max(len(events) - 1, 1)
    times = [start + (end - start) * (i / count) for i in range(len(events))]
    for ev, t in zip(events, times):
        ReviewEvent.objects.filter(pk=ev.pk).update(created_at=t)
        order = ev.params.get("order")
        step = ReviewStep.objects.filter(request=review, order=order).first() if order else None
        if ev.code == "step_started" and step:
            ReviewStep.objects.filter(pk=step.pk).update(started_at=t)
        elif ev.code in ("step_passed", "step_skipped") and step:
            ReviewStep.objects.filter(pk=step.pk).update(finished_at=t)
        elif ev.kind == "decision" and step:
            ReviewAssignment.objects.filter(step=step, decided_by=ev.actor).exclude(decision="pending").update(
                decided_at=t
            )
        elif ev.code == "resubmitted":
            Attachment.objects.filter(
                content_type=ContentType.objects.get_for_model(ReviewRequest),
                object_id=review.pk,
                kind=f"v{ev.version}",
            ).update(created_at=t)
    Attachment.objects.filter(
        content_type=ContentType.objects.get_for_model(ReviewRequest), object_id=review.pk, kind="v1"
    ).update(created_at=times[0])
    review.refresh_from_db()
    finished = times[-1] if review.status in ReviewRequest.FINISHED else None
    ReviewRequest.objects.filter(pk=review.pk).update(created_at=times[0], updated_at=times[-1], finished_at=finished)
    Notification.objects.filter(module=MODULE, created_at__gte=since).update(
        created_at=end, is_read=last_days_ago >= 2
    )


# --- Seed ------------------------------------------------------------------------------------------------


def _routes(manager, users, groups) -> dict:
    purchase = services.create_route(
        manager,
        {
            "name": PURCHASE,
            "description": "ขอซื้อของ เบิกเงินสดย่อย หรือขออนุมัติค่าใช้จ่าย",
            "steps": [
                {"name": "หัวหน้างาน", "rule": "all", "reviewer_ids": [users["prasert"].pk]},
                {"name": "ฝ่ายบัญชี", "rule": "any", "group_id": groups["ฝ่ายบัญชี"].pk},
                {"name": "ผู้จัดการ", "rule": "all", "reviewer_ids": [users["wipa"].pk]},
            ],
        },
    )
    general = services.create_route(
        manager,
        {
            "name": GENERAL,
            "description": "เอกสารทั่วไปที่ต้องให้หัวหน้าดูก่อน",
            "steps": [{"name": "หัวหน้างาน", "rule": "all", "reviewer_ids": [users["prasert"].pk]}],
        },
    )
    return {PURCHASE: purchase, GENERAL: general}


def seed(users: dict, groups: dict) -> None:
    """Routes + one request per state + a delegation. `users` maps username -> User,
    `groups` maps group name -> Group."""
    grant_access(groups)
    for user in users.values():
        clear_cache(user)  # levels were cached before the review access existed
    routes = _routes(users["wipa"], users, groups)
    today = timezone.localdate()
    decide = lambda who, review, decision="approve", comment="": services.decide(  # noqa: E731
        users[who], ReviewRequest.objects.get(pk=review.pk), decision=decision, comment=comment, version=review.version
    )

    def submit(who, route, title, description, files, due_in=None):
        due = (today + timedelta(days=due_in)) if due_in is not None else None
        review = services.submit(
            users[who],
            title=title,
            description=description,
            route=routes[route],
            files=files,
            due_date=due if due is None or due >= today else None,  # submit refuses past dates
        )
        if due is not None and due < today:  # a request that became overdue after it was sent
            ReviewRequest.objects.filter(pk=review.pk).update(due_date=due)
            review.due_date = due
        return review

    # 1. Waiting for the chief (prasert).
    since = timezone.now()
    r = submit(
        "somchai", PURCHASE, "ขออนุมัติซื้อลูกปืน 6205 จำนวน 20 ตัว",
        "ใช้สำรองสำหรับปั๊มลมและสายพานลำเลียง ราคาตามใบเสนอราคาแนบ", [sample_pdf("Quotation bearing 6205")], due_in=5,
    )
    _backdate(r, 1, 1, since)

    # 2. Stuck at accounting for 4 days (overdue, with a question from accounting).
    since = timezone.now()
    r = submit(
        "malee", PURCHASE, "เบิกเงินสดย่อย ค่าอะไหล่ปั๊มลม",
        "ซื้อสายพานและลูกปืนจากร้านใกล้โรงงาน จ่ายเงินสดไปก่อน",
        [sample_pdf("Receipt air compressor parts"), sample_png("Receipt photo")], due_in=-1,
    )
    decide("prasert", r, comment="ราคาเหมาะสม อนุมัติครับ")
    services.comment(users["nok"], r, text="ใบเสร็จมีแค่ใบเดียว ขอใบกำกับภาษีด้วยค่ะ")
    _backdate(r, 6, 4, since)

    # 3. Sent back for changes.
    since = timezone.now()
    r = submit(
        "wichai", GENERAL, "แผนบำรุงรักษาเชิงป้องกัน (PM) ประจำปี",
        "ตารางรอบ PM ของเครื่องจักรทั้งหมดในโรงงาน", [sample_pdf("PM plan draft")],
    )
    decide("prasert", r, "changes", "ตารางยังไม่ครบเครื่อง FIL-02 และ CNV-03 กรุณาเพิ่มก่อนครับ")
    _backdate(r, 3, 2, since)

    # 4. Version 2 sent after changes were asked, waiting for the chief again.
    since = timezone.now()
    r = submit(
        "anan", PURCHASE, "ขอซื้อเครื่องเชื่อม TIG 1 เครื่อง",
        "ใช้ซ่อมโครงสายพานและงานเชื่อมทั่วไป", [sample_pdf("Quotation TIG welder")], due_in=10,
    )
    decide("prasert", r, "changes", "ขอเปรียบเทียบราคาอีกอย่างน้อย 1 เจ้า")
    services.resubmit(
        users["anan"], ReviewRequest.objects.get(pk=r.pk),
        note="แนบใบเสนอราคาเจ้าที่ 2 เพิ่มแล้วครับ ถูกกว่าเดิม 8%", files=[sample_pdf("Quotation TIG welder 2")],
        version=r.version,
    )
    _backdate(r, 5, 1, since)

    # 5. Approved all the way.
    since = timezone.now()
    r = submit(
        "somchai", PURCHASE, "ขออนุมัติค่าอบรมความปลอดภัยพนักงานใหม่",
        "อบรม 1 วัน 12 คน โดยวิทยากรภายนอก", [sample_pdf("Training quotation")],
    )
    decide("prasert", r)
    decide("nok", r, comment="งบประมาณเพียงพอค่ะ")
    decide("wipa", r)
    _backdate(r, 9, 7, since)

    # 6. Rejected by the manager.
    since = timezone.now()
    r = submit(
        "malee", PURCHASE, "ขอซื้อรถโฟล์คลิฟท์มือสอง 1 คัน",
        "ใช้เสริมคลังสินค้า ราคา 380,000 บาท", [sample_pdf("Used forklift offer")],
    )
    decide("prasert", r)
    decide("kanya", r)
    decide("wipa", r, "reject", "งบประมาณปีนี้เต็มแล้ว ขอเลื่อนไปพิจารณาไตรมาสหน้า")
    _backdate(r, 8, 6, since)

    # 7. Cancelled by the submitter.
    since = timezone.now()
    r = submit("somchai", GENERAL, "ขอเปลี่ยนรุ่นแท็บเล็ตหน้าไลน์", "", [sample_png("Tablet spec")])
    services.cancel(users["somchai"], r, note="ซื้อผิดรุ่น ขอยกเลิกแล้วส่งใหม่")
    _backdate(r, 4, 3, since)

    # 8. Waiting for the manager (last step), two days.
    since = timezone.now()
    r = submit(
        "anan", PURCHASE, "ขอซื้อชุดเครื่องมือช่าง 1 ชุด",
        "ประแจ ไขควง คีม สำหรับช่างกะดึก", [sample_pdf("Toolset quotation")], due_in=3,
    )
    decide("prasert", r)
    decide("kanya", r)
    _backdate(r, 4, 2, since)

    # A delegation next week: the manager is away, the chief decides for her.
    start = today + timedelta(days=7 - today.weekday())  # next Monday
    services.create_delegation(
        users["wipa"],
        delegate=users["prasert"],
        start_date=start,
        end_date=start + timedelta(days=6),
        note="ไปดูงานต่างประเทศ",
    )
