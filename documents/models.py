"""Data of the documents module (see docs/DOCUMENTS.md §4). No flow logic here:
the rules live in services.py."""

from __future__ import annotations

import os
import uuid

from django.conf import settings
from django.contrib.auth.models import Group
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from reviews.models import ReviewRequest, ReviewRoute

MODULE = "documents"
RESERVED_PREFIXES = ("MR", "RV")  # maintenance / review document numbers


class Category(models.Model):
    """A kind of document ("การเงิน"): decides the number prefix, who sees every
    document of it, and which review route it goes through (none = no review)."""

    name = models.CharField("ชื่อหมวด", max_length=80, unique=True)
    prefix = models.CharField(
        "ตัวอักษรนำเลขที่",
        max_length=5,
        unique=True,
        validators=[RegexValidator(r"^[A-Z]{2,5}$", "2-5 ตัวอักษรอังกฤษพิมพ์ใหญ่")],
        help_text="เช่น FN → FN-6912-0001",
    )
    groups = models.ManyToManyField(
        Group, blank=True, related_name="+", verbose_name="กลุ่มที่เห็นเอกสารทุกใบในหมวดนี้"
    )
    review_route = models.ForeignKey(
        ReviewRoute,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="สายรีวิว",
        help_text="ว่าง = ไม่ต้องรีวิว (ส่งแล้วเสร็จเลย)",
    )
    is_active = models.BooleanField("ใช้งานอยู่", default=True)
    order = models.PositiveSmallIntegerField("ลำดับ", default=0)

    class Meta:
        verbose_name = "หมวดเอกสาร"
        verbose_name_plural = "หมวดเอกสาร"
        ordering = ["order", "name"]

    def __str__(self):
        return self.name


def template_upload_to(instance, filename):
    _, ext = os.path.splitext(filename)
    return f"templates/{uuid.uuid4().hex}{ext.lower()}"


class FormTemplate(models.Model):
    """One revision of a Word/Excel form. Editing a template = a new revision;
    documents keep pointing at the revision they were made with."""

    class Kind(models.TextChoices):
        DOCX = "docx", "Word (.docx)"
        XLSX = "xlsx", "Excel (.xlsx)"

    class Status(models.TextChoices):
        DRAFT = "draft", "ร่าง (ยังไม่เปิดใช้)"
        ACTIVE = "active", "ใช้งานอยู่"
        RETIRED = "retired", "เลิกใช้"

    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="templates", verbose_name="หมวด")
    code = models.CharField("รหัสแม่แบบ", max_length=20, help_text="เช่น FN-01")
    name = models.CharField("ชื่อแม่แบบ", max_length=120)
    revision = models.PositiveIntegerField("Rev", default=1)
    kind = models.CharField(max_length=4, choices=Kind.choices)
    # Never served directly: only managers download it, through the API.
    source = models.FileField("ไฟล์ต้นฉบับ", upload_to=template_upload_to, max_length=255)
    # [{"name","type","options","label","required","help","row_group","row","column","order"}]
    fields = models.JSONField(default=list, blank=True)
    amount_field = models.CharField("ช่องยอดเงิน", max_length=40, blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.DRAFT, db_index=True)
    warnings = models.JSONField(default=list, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)
    activated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "แม่แบบฟอร์ม"
        verbose_name_plural = "แม่แบบฟอร์ม"
        ordering = ["category__order", "category__name", "code", "-revision"]
        constraints = [
            models.UniqueConstraint(fields=["code", "revision"], name="unique_template_revision"),
            models.UniqueConstraint(
                fields=["code"], condition=Q(status="active"), name="one_active_template_per_code"
            ),
        ]

    def __str__(self):
        return f"{self.code} Rev.{self.revision} {self.name}"

    def read_source(self) -> bytes:
        with self.source.open("rb") as fh:
            return fh.read()


class Document(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "ร่าง"
        IN_REVIEW = "in_review", "กำลังรีวิว"
        CHANGES = "changes", "ส่งกลับให้แก้"
        APPROVED = "approved", "อนุมัติแล้ว"
        REJECTED = "rejected", "ไม่อนุมัติ"
        CANCELLED = "cancelled", "ยกเลิก"
        DONE = "done", "เสร็จสิ้น"

    EDITABLE = [Status.DRAFT, Status.CHANGES]
    CANCELLABLE = [Status.DRAFT, Status.CHANGES, Status.IN_REVIEW]
    COMPLETED = [Status.APPROVED, Status.DONE]

    number = models.CharField("เลขที่", max_length=20, unique=True, editable=False)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="documents", verbose_name="หมวด")
    template = models.ForeignKey(FormTemplate, on_delete=models.PROTECT, related_name="documents", verbose_name="แม่แบบ")
    title = models.CharField("เรื่อง", max_length=200)
    data = models.JSONField("ค่าที่กรอก", default=dict, blank=True)
    doc_date = models.DateField("วันที่เอกสาร", db_index=True)
    status = models.CharField("สถานะ", max_length=10, choices=Status.choices, default=Status.DRAFT, db_index=True)
    requester = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="documents_requested", verbose_name="ผู้ขอ"
    )
    department = models.CharField("แผนก", max_length=100, blank=True)
    amount = models.DecimalField("ยอดเงิน", max_digits=14, decimal_places=2, null=True, blank=True)
    review = models.ForeignKey(
        ReviewRequest, on_delete=models.SET_NULL, null=True, blank=True, related_name="documents", verbose_name="เรื่องรีวิว"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="documents_created", verbose_name="ผู้สร้าง"
    )
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    submitted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "เอกสาร"
        verbose_name_plural = "เอกสาร"
        ordering = ["-doc_date", "-number"]
        indexes = [
            models.Index(fields=["requester", "status"]),
            models.Index(fields=["category", "doc_date"]),
        ]

    def __str__(self):
        return f"{self.number} {self.title}"

    def get_absolute_url(self):
        return f"/documents/doc.html?no={self.number}"


class DocumentEvent(models.Model):
    """Timeline of a document. `kind` groups entries for the UI; `code` + `params`
    say what happened (translated by the frontend)."""

    class Kind(models.TextChoices):
        FLOW = "flow", "ความคืบหน้า"
        REVIEW = "review", "ผลรีวิว"
        EDIT = "edit", "แก้ไข"
        DOWNLOAD = "download", "ดาวน์โหลด"

    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    code = models.CharField(max_length=40)
    params = models.JSONField(default=dict, blank=True)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        verbose_name = "ประวัติเอกสาร"
        verbose_name_plural = "ประวัติเอกสาร"
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.document.number} {self.code}"
