"""
Demo data for the documents module (called by `manage.py seed_demo`): three
categories, the example templates, ~10 documents in every state with a believable
history, and sample signatures. Everything goes through the services (the review
steps through the review module), then timestamps are moved back in time.
Nothing here is somebody's real document: the company and the people are made up.
"""

from __future__ import annotations

import io
import math
import random
from datetime import timedelta

from django.core.files.base import ContentFile
from django.db.models import Q
from django.utils import timezone
from PIL import Image, ImageDraw

from core.models import DocumentCounter, Level, ModuleAccess, Notification, Profile
from core.permissions import clear_cache
from reviews import demo as reviews_demo
from reviews import services as review_services
from reviews.models import ReviewRequest, ReviewRoute

from . import examples, receivers, services
from .models import MODULE, Category, Document, DocumentEvent, FormTemplate

# Access per group (ModuleAccess for "documents"). "จอแสดงผล" gets none.
GROUP_LEVELS = {
    "ฝ่ายผลิต": Level.USE,
    "ช่างซ่อมบำรุง": Level.USE,
    "หัวหน้าซ่อมบำรุง": Level.USE,
    "ฝ่ายบัญชี": Level.USE,
    "ผู้บริหาร": Level.MANAGE,
}
NO_ACCESS_GROUPS = ["จอแสดงผล"]

DEPARTMENTS = {
    "somchai": "ผสมยา",
    "malee": "บรรจุ",
    "wichai": "ซ่อมบำรุง",
    "anan": "ซ่อมบำรุง",
    "prasert": "ซ่อมบำรุง",
    "nok": "บัญชี",
    "kanya": "บัญชี",
    "wipa": "ผู้บริหาร",
}
SIGNERS = ("prasert", "nok", "wipa", "somchai")


# --- Reset / access / people ------------------------------------------------------------------------------------


def reset() -> None:
    """Delete every document, template, category and the numbers they used."""
    DocumentEvent.objects.all().delete()
    Document.objects.all().delete()
    for tpl in FormTemplate.objects.all():
        tpl.source.delete(save=False)  # the file on disk too
    FormTemplate.objects.all().delete()
    prefixes = list(Category.objects.values_list("prefix", flat=True))
    Category.objects.all().delete()
    if prefixes:
        counters = Q()
        for prefix in prefixes:
            counters |= Q(key__startswith=f"{prefix}-")
        DocumentCounter.objects.filter(counters).delete()


def grant_access(groups: dict) -> None:
    for name, level in GROUP_LEVELS.items():
        ModuleAccess.objects.update_or_create(group=groups[name], module=MODULE, defaults={"level": level})
    ModuleAccess.objects.filter(module=MODULE, group__name__in=NO_ACCESS_GROUPS).delete()


def signature_png(seed: str) -> bytes:
    """A hand-written looking squiggle drawn with code (not anybody's real signature)."""
    rng = random.Random(seed)
    img = Image.new("RGBA", (360, 120), (255, 255, 255, 0))
    draw = ImageDraw.Draw(img)
    ink = (20, 40, 120, 255)
    x, points = 20.0, []
    phase, amp = rng.uniform(0, 3), rng.uniform(18, 30)
    while x < 330:
        y = 70 + amp * math.sin(x / rng.uniform(9, 12) + phase) * math.exp(-((x - 180) ** 2) / 40000) - (x - 20) * 0.06
        points.append((x, y))
        x += 3
    draw.line(points, fill=ink, width=4, joint="curve")
    draw.line([(30, 100), (200, 92), (320, 78)], fill=ink, width=3)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def prepare_people(users: dict) -> None:
    for username, department in DEPARTMENTS.items():
        profile = Profile.for_user(users[username])
        if not profile.department:
            profile.department = department
            profile.save(update_fields=["department"])
    for username in SIGNERS:
        profile = Profile.for_user(users[username])
        if not profile.signature:
            profile.signature.save(f"signature-{username}.png", ContentFile(signature_png(username)))


# --- Back-dating ---------------------------------------------------------------------------------------------------------


def _backdate(doc: Document, first_days_ago: float, last_days_ago: float, since) -> None:
    """Spread the document's events from `first_days_ago` to `last_days_ago` and move the
    document, its review (through the review demo's helper) and its notifications to match."""
    now = timezone.now()
    events = list(doc.events.order_by("id"))
    start = now - timedelta(days=first_days_ago, hours=2)
    end = now - timedelta(days=last_days_ago, minutes=5)
    count = max(len(events) - 1, 1)
    times = [start + (end - start) * (i / count) for i in range(len(events))]
    submitted = None
    for ev, t in zip(events, times):
        DocumentEvent.objects.filter(pk=ev.pk).update(created_at=t)
        if ev.code == "submitted" and submitted is None:
            submitted = t
    Document.objects.filter(pk=doc.pk).update(
        created_at=times[0], updated_at=times[-1], submitted_at=submitted, doc_date=timezone.localdate(times[0])
    )
    doc.refresh_from_db()
    if doc.review_id:
        reviews_demo._backdate(ReviewRequest.objects.get(pk=doc.review_id), first_days_ago, last_days_ago, since)
    Notification.objects.filter(module=MODULE, created_at__gte=since).update(created_at=end, is_read=last_days_ago >= 2)


# --- Seed ----------------------------------------------------------------------------------------------------------------------


def _categories(manager, groups, route) -> dict:
    accounting, execs = groups["ฝ่ายบัญชี"].pk, groups["ผู้บริหาร"].pk
    make = lambda **kw: services.create_category(manager, kw)  # noqa: E731
    return {
        "FN": make(name="การเงิน", prefix="FN", group_ids=[accounting, execs], review_route_id=route.pk, order=1),
        "PO": make(name="จัดซื้อ", prefix="PO", group_ids=[accounting, execs], review_route_id=route.pk, order=2),
        "GN": make(name="ทั่วไป", prefix="GN", order=3),
    }


def _templates(manager, categories) -> dict:
    def make(category, code, name, filename, data):
        tpl = services.import_template(
            manager, category=categories[category], code=code, name=name, file=_upload(filename, data)
        )
        services.update_template(
            manager,
            tpl,
            {
                "fields": [
                    {"name": n, "label": label, "required": True}
                    for n, label in (REQUIRED.get(code) or {}).items()
                ]
                + [{"name": n, "label": label} for n, label in (LABELS.get(code) or {}).items()]
            },
        )
        return services.activate(manager, tpl)

    return {
        "FN-01": make("FN", "FN-01", "ใบขอเบิกเงิน", examples.EXPENSE_FILENAME, examples.build_expense_docx()),
        "PO-01": make("PO", "PO-01", "ใบขออนุมัติซื้อ", examples.PURCHASE_FILENAME, examples.build_purchase_xlsx()),
        "GN-01": make("GN", "GN-01", "บันทึกข้อความ", "memo.docx", examples.build_memo_docx()),
    }


REQUIRED = {
    "FN-01": {"pay_to": "จ่ายให้", "purpose": "เพื่อ"},
    "PO-01": {"vendor": "ผู้ขาย"},
    "GN-01": {"to_whom": "ถึง", "body": "ข้อความ"},
}
LABELS = {
    "FN-01": {"pay_method": "วิธีจ่ายเงิน", "receipt_attached": "แนบใบเสร็จรับเงิน", "total": "รวมเงิน"},
    "PO-01": {"need_by": "ต้องการภายใน"},
}
# Table columns take the label of their row fields (item_1, item_2, ...).
for _n in range(1, 6):
    LABELS["FN-01"].update({f"item_{_n}": "รายการ", f"amount_{_n}": "จำนวนเงิน (บาท)"})
for _n in range(1, 9):
    LABELS["PO-01"].update({f"item_{_n}": "รายการ", f"qty_{_n}": "จำนวน", f"price_{_n}": "ราคา/หน่วย"})


def _upload(name: str, data: bytes):
    from django.core.files.uploadedfile import SimpleUploadedFile

    return SimpleUploadedFile(name, data, content_type="application/octet-stream")


def seed(users: dict, groups: dict) -> None:
    """Categories, templates and one document per state. `users` maps username -> User, `groups`
    maps group name -> Group. Needs the review routes of reviews.demo to exist."""
    grant_access(groups)
    for user in users.values():
        clear_cache(user)  # levels were cached before the documents access existed
    prepare_people(users)
    route = ReviewRoute.objects.get(name=reviews_demo.PURCHASE)
    categories = _categories(users["wipa"], groups, route)
    templates = _templates(users["wipa"], categories)
    today = timezone.localdate()

    def create(who, code, title, data, submit=False, note=""):
        doc = services.create_draft(users[who], templates[code], title=title, data=data)
        if submit:
            doc.refresh_from_db()
            doc = services.submit(users[who], doc, updated_at=doc.updated_at, note=note)
        return doc

    def decide(who, doc, decision="approve", comment=""):
        review = ReviewRequest.objects.get(pk=Document.objects.get(pk=doc.pk).review_id)
        review_services.decide(users[who], review, decision=decision, comment=comment, version=review.version)
        review.refresh_from_db()
        # In production the signals fire right after each commit; here the whole seed is one transaction.
        if review.status == ReviewRequest.Status.CHANGES:
            receivers.handle_changes_requested(review, users[who], comment)
        elif review.status in ReviewRequest.FINISHED:
            receivers.handle_review_finished(review, review.status)
        return Document.objects.get(pk=doc.pk)

    def expense(**kw):
        data = {"pay_method": "เงินสด", "receipt_attached": True}
        data.update(kw)
        return data

    # 1-2. Drafts nobody sent yet.
    since = timezone.now()
    d = create("somchai", "FN-01", "เบิกค่าน้ำมันรถส่งของ เดือนนี้", expense(
        pay_to="ปั๊มน้ำมันหน้าโรงงาน", purpose="ค่าน้ำมันรถกระบะส่งของ 4 ครั้ง", item_1="น้ำมันดีเซล 4 ครั้ง", amount_1="3200",
    ))
    _backdate(d, 0.1, 0.1, since)
    since = timezone.now()
    d = create("malee", "GN-01", "ขอใช้ห้องประชุมใหญ่", {"to_whom": "ผู้จัดการฝ่ายบริหาร", "body": "ขอใช้ห้องประชุมใหญ่วันศุกร์ 13.00-16.00 น. เพื่ออบรมพนักงานใหม่"})
    _backdate(d, 1, 1, since)

    # 3. Waiting for the chief (prasert).
    since = timezone.now()
    d = create("somchai", "FN-01", "เบิกค่าอะไหล่ปั๊มลม", expense(
        pay_to="ร้านวัสดุเจริญ", purpose="ซื้อสายพานและลูกปืนสำหรับปั๊มลม\nจ่ายเงินสดไปก่อน", item_1="สายพาน B-52", amount_1="850",
        item_2="ลูกปืน 6205", amount_2="420.50", item_3="จาระบี", amount_3="95",
    ), submit=True, note="ด่วนครับ เครื่องหยุดรออยู่")
    _backdate(d, 1, 1, since)

    # 4. Stuck at accounting for 4 days.
    since = timezone.now()
    d = create("malee", "PO-01", "ขอซื้อถุงมือและหมวกคลุมผม", {
        "vendor": "บริษัท เซฟตี้ซัพพลาย จำกัด", "need_by": (today + timedelta(days=7)).isoformat(),
        "item_1": "ถุงมือไนไตร (กล่อง 100 ชิ้น)", "qty_1": "20", "price_1": "135",
        "item_2": "หมวกคลุมผม (แพ็ก 100 ชิ้น)", "qty_2": "10", "price_2": "88.50",
    }, submit=True)
    decide("prasert", d, comment="ตามจำนวนพนักงานแล้ว")
    _backdate(d, 6, 4, since)

    # 5. Sent back for changes.
    since = timezone.now()
    d = create("anan", "FN-01", "เบิกค่าเดินทางไปดูเครื่องจักรที่ระยอง", expense(
        pay_to="อนันต์ มือดี", purpose="ค่าน้ำมันและทางด่วน ไป-กลับ", item_1="ทางด่วน", amount_1="160", item_2="น้ำมัน", amount_2="540",
        pay_method="โอนเข้าบัญชี", receipt_attached=False,
    ), submit=True)
    decide("prasert", d, "changes", "ขอใบเสร็จทางด่วนแนบด้วยครับ")
    _backdate(d, 3, 2, since)

    # 6. Version 2 sent after changes were asked, waiting for the chief again.
    since = timezone.now()
    d = create("wichai", "PO-01", "ขอซื้อตลับลูกปืนสำรองสายพาน", {
        "vendor": "ร้านอะไหล่เอ็นเอ็น", "need_by": (today + timedelta(days=10)).isoformat(),
        "item_1": "ตลับลูกปืน UCP208", "qty_1": "8", "price_1": "320", "item_2": "ซีลกันฝุ่น", "qty_2": "8", "price_2": "45",
    }, submit=True)
    d = decide("prasert", d, "changes", "ขอเปรียบเทียบราคาอีกเจ้าหนึ่ง")
    d = services.update_draft(users["wichai"], d, updated_at=d.updated_at, data={"vendor": "ร้านอะไหล่เอ็นเอ็น (ลดราคาแล้ว)", "price_1": "295"})
    services.submit(users["wichai"], d, updated_at=d.updated_at, note="ต่อรองราคาแล้ว ถูกลง 8%")
    _backdate(Document.objects.get(pk=d.pk), 5, 1, since)

    # 7. Approved all the way: three signatures on the file.
    since = timezone.now()
    d = create("somchai", "FN-01", "เบิกค่าอบรมความปลอดภัยพนักงานใหม่", expense(
        pay_to="สถาบันอบรมเซฟตี้ไทย", purpose="ค่าวิทยากรอบรมความปลอดภัย 1 วัน", item_1="ค่าวิทยากร", amount_1="12000",
        item_2="ค่าเอกสาร", amount_2="1500", pay_method="เช็ค",
    ), submit=True)
    decide("prasert", d)
    decide("nok", d, comment="งบประมาณเพียงพอค่ะ")
    decide("wipa", d)
    _backdate(d, 9, 7, since)

    # 8. Rejected by the manager.
    since = timezone.now()
    d = create("malee", "PO-01", "ขอซื้อรถโฟล์คลิฟท์มือสอง", {
        "vendor": "ยนตกรรมมือสอง", "need_by": (today + timedelta(days=30)).isoformat(), "item_1": "โฟล์คลิฟท์ 2.5 ตัน", "qty_1": "1", "price_1": "380000",
    }, submit=True)
    decide("prasert", d)
    decide("kanya", d)
    decide("wipa", d, "reject", "งบประมาณปีนี้เต็มแล้ว ขอเลื่อนไปไตรมาสหน้า")
    _backdate(d, 8, 6, since)

    # 9. Cancelled by the requester while it was being reviewed.
    since = timezone.now()
    d = create("somchai", "FN-01", "เบิกค่าอาหารทำงานล่วงเวลา", expense(
        pay_to="ร้านข้าวต้มหน้าโรงงาน", purpose="อาหารพนักงานทำโอที", item_1="ข้าวกล่อง 20 กล่อง", amount_1="1000",
    ), submit=True)
    services.cancel(users["somchai"], Document.objects.get(pk=d.pk), note="ส่งผิดหมวด จะส่งใหม่")
    _backdate(d, 4, 3, since)

    # 10. A memo without a review route: done as soon as it is sent.
    since = timezone.now()
    d = create("wichai", "GN-01", "แจ้งหยุดซ่อมบำรุงเครื่องบรรจุขวดวันเสาร์", {
        "to_whom": "ทุกแผนก", "body": "ขอแจ้งหยุดเครื่องบรรจุขวด FIL-02 วันเสาร์นี้ 08.00-17.00 น. เพื่อเปลี่ยนชุดซีลหัวบรรจุ\nขออภัยในความไม่สะดวก",
    }, submit=True)
    _backdate(d, 2, 2, since)

    # 11. Waiting for the manager (last step).
    since = timezone.now()
    d = create("anan", "FN-01", "เบิกค่าเครื่องมือช่างสำหรับกะดึก", expense(
        pay_to="ร้านเครื่องมือช่างไทย", purpose="ประแจ ไขควง คีม สำหรับช่างกะดึก", item_1="ชุดประแจรวม", amount_1="1890",
        item_2="ไขควงชุด", amount_2="650", pay_method="โอนเข้าบัญชี",
    ), submit=True)
    decide("prasert", d)
    decide("kanya", d)
    _backdate(d, 4, 2, since)
