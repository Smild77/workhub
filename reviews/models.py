"""
Data of the review module (see docs/REVIEWS.md §2). No flow logic here: the
rules live in services.py.
"""

from django.conf import settings
from django.contrib.auth.models import Group
from django.contrib.contenttypes.fields import GenericForeignKey, GenericRelation
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.utils import timezone

from core.models import Attachment

MODULE = "review"


class StepRule(models.TextChoices):
    ALL = "all", "ต้องผ่านทุกคน"
    ANY = "any", "คนใดคนหนึ่งพอ"


class ReviewRoute(models.Model):
    """Template of a review chain. Copied into the request at submit time."""

    name = models.CharField("ชื่อสาย", max_length=120, unique=True)
    description = models.TextField("คำอธิบาย", blank=True)
    is_active = models.BooleanField("ใช้งานอยู่", default=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "สายรีวิว"
        verbose_name_plural = "สายรีวิว"
        ordering = ["name"]

    def __str__(self):
        return self.name


class RouteStep(models.Model):
    route = models.ForeignKey(ReviewRoute, on_delete=models.CASCADE, related_name="steps")
    order = models.PositiveSmallIntegerField("ลำดับ")
    name = models.CharField("ชื่อขั้น", max_length=80)
    rule = models.CharField("เงื่อนไข", max_length=3, choices=StepRule.choices, default=StepRule.ALL)
    reviewers = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="+", verbose_name="ผู้รีวิว")
    # PROTECT: silently dropping the group would let a request skip its approval.
    reviewer_group = models.ForeignKey(
        Group, on_delete=models.PROTECT, null=True, blank=True, related_name="+", verbose_name="กลุ่มผู้รีวิว"
    )

    class Meta:
        verbose_name = "ขั้นของสายรีวิว"
        verbose_name_plural = "ขั้นของสายรีวิว"
        ordering = ["route", "order"]
        constraints = [models.UniqueConstraint(fields=["route", "order"], name="unique_route_step_order")]

    def __str__(self):
        return f"{self.order}. {self.name}"


class ReviewRequest(models.Model):
    class Status(models.TextChoices):
        IN_REVIEW = "in_review", "กำลังรีวิว"
        CHANGES = "changes", "ส่งกลับให้แก้"
        APPROVED = "approved", "อนุมัติแล้ว"
        REJECTED = "rejected", "ไม่อนุมัติ"
        CANCELLED = "cancelled", "ยกเลิก"

    ACTIVE = [Status.IN_REVIEW, Status.CHANGES]
    FINISHED = [Status.APPROVED, Status.REJECTED, Status.CANCELLED]

    number = models.CharField("เลขที่", max_length=20, unique=True, editable=False)
    title = models.CharField("เรื่อง", max_length=200)
    description = models.TextField("รายละเอียด", blank=True)
    route = models.ForeignKey(
        ReviewRoute, on_delete=models.PROTECT, null=True, blank=True, related_name="requests", verbose_name="สายรีวิว"
    )
    submitter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="reviews_submitted", verbose_name="ผู้ส่ง"
    )
    status = models.CharField("สถานะ", max_length=12, choices=Status.choices, default=Status.IN_REVIEW, db_index=True)
    current_step = models.PositiveSmallIntegerField("ขั้นปัจจุบัน (ลำดับ)", default=0)
    version = models.PositiveIntegerField("เวอร์ชัน", default=1)
    due_date = models.DateField("กำหนดเสร็จ", null=True, blank=True)

    # Set when another module (e.g. documents) sends its own item in.
    source_module = models.CharField("หมวดต้นทาง", max_length=40, blank=True)
    source_type = models.ForeignKey(ContentType, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    source_id = models.PositiveBigIntegerField(null=True, blank=True)
    source = GenericForeignKey("source_type", "source_id")

    created_at = models.DateTimeField("ส่งเมื่อ", default=timezone.now, db_index=True)
    updated_at = models.DateTimeField("อัปเดตล่าสุด", auto_now=True)
    finished_at = models.DateTimeField("จบเมื่อ", null=True, blank=True)

    attachments = GenericRelation(Attachment)

    class Meta:
        verbose_name = "เรื่องรีวิว"
        verbose_name_plural = "เรื่องรีวิว"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["submitter", "status"])]

    def __str__(self):
        return f"{self.number} {self.title}"

    def get_absolute_url(self):
        return f"/reviews/request.html?no={self.number}"

    @property
    def is_active(self) -> bool:
        return self.status in self.ACTIVE

    @property
    def is_overdue(self) -> bool:
        return bool(self.due_date and self.is_active and self.due_date < timezone.localdate())


class ReviewStep(models.Model):
    class Status(models.TextChoices):
        WAITING = "waiting", "รอถึงคิว"
        ACTIVE = "active", "กำลังรีวิว"
        DONE = "done", "ผ่านแล้ว"
        SKIPPED = "skipped", "ข้าม"

    request = models.ForeignKey(ReviewRequest, on_delete=models.CASCADE, related_name="steps")
    order = models.PositiveSmallIntegerField()
    name = models.CharField(max_length=80)
    rule = models.CharField(max_length=3, choices=StepRule.choices, default=StepRule.ALL)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.WAITING)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "ขั้นรีวิว"
        verbose_name_plural = "ขั้นรีวิว"
        ordering = ["request", "order"]
        constraints = [models.UniqueConstraint(fields=["request", "order"], name="unique_review_step_order")]

    def __str__(self):
        return f"{self.request.number} · {self.order}. {self.name}"


class ReviewAssignment(models.Model):
    class Decision(models.TextChoices):
        PENDING = "pending", "รอตัดสิน"
        APPROVED = "approved", "อนุมัติ"
        CHANGES = "changes", "ให้แก้ไข"
        REJECTED = "rejected", "ไม่อนุมัติ"
        NOT_NEEDED = "not_needed", "ไม่ต้องตัดสินแล้ว"

    step = models.ForeignKey(ReviewStep, on_delete=models.CASCADE, related_name="assignments")
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="review_assignments", verbose_name="ผู้รีวิว"
    )
    decision = models.CharField(max_length=10, choices=Decision.choices, default=Decision.PENDING, db_index=True)
    # Who really clicked: the reviewer, or somebody acting for them.
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    version_seen = models.PositiveIntegerField(null=True, blank=True)
    comment = models.TextField(blank=True)
    last_reminded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "ผู้รีวิวในขั้น"
        verbose_name_plural = "ผู้รีวิวในขั้น"
        ordering = ["step", "id"]
        constraints = [models.UniqueConstraint(fields=["step", "reviewer"], name="unique_step_reviewer")]

    def __str__(self):
        return f"{self.step} · {self.reviewer} · {self.decision}"


class ReviewEvent(models.Model):
    """Timeline + comments. `kind` groups them for the UI, `code` + `params`
    say what happened (translated by the frontend)."""

    class Kind(models.TextChoices):
        FLOW = "flow", "ความคืบหน้า"
        DECISION = "decision", "การตัดสิน"
        COMMENT = "comment", "ความคิดเห็น"
        ADMIN = "admin", "ผู้ดูแล"

    request = models.ForeignKey(ReviewRequest, on_delete=models.CASCADE, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    code = models.CharField(max_length=40)
    params = models.JSONField(default=dict, blank=True)
    version = models.PositiveIntegerField(default=1)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        verbose_name = "ประวัติเรื่องรีวิว"
        verbose_name_plural = "ประวัติเรื่องรีวิว"
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.request.number} {self.code}"


class ReviewDelegate(models.Model):
    """From start_date to end_date (inclusive) `delegate` may decide for `user`."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="delegations_given", verbose_name="เจ้าของงาน"
    )
    delegate = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="delegations_received", verbose_name="คนทำแทน"
    )
    start_date = models.DateField("เริ่ม")
    end_date = models.DateField("ถึง (รวมวันนี้)")
    note = models.CharField("หมายเหตุ", max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+", verbose_name="ผู้สร้าง"
    )
    created_at = models.DateTimeField(default=timezone.now)
    cancelled_at = models.DateTimeField("ยกเลิกเมื่อ", null=True, blank=True)

    class Meta:
        verbose_name = "คนทำแทน"
        verbose_name_plural = "คนทำแทน"
        ordering = ["-start_date", "-id"]
        indexes = [models.Index(fields=["delegate", "start_date", "end_date"])]

    def __str__(self):
        return f"{self.delegate} แทน {self.user} {self.start_date}–{self.end_date}"

    def is_effective(self, on=None) -> bool:
        on = on or timezone.localdate()
        return self.cancelled_at is None and self.start_date <= on <= self.end_date
