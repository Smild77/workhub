from django.conf import settings
from django.contrib.contenttypes.fields import GenericRelation
from django.db import models
from django.utils import timezone

from core.models import Attachment

MODULE = "maintenance"


class Machine(models.Model):
    code = models.CharField("รหัสเครื่อง", max_length=30, unique=True)
    name = models.CharField("ชื่อเครื่อง", max_length=120)
    location = models.CharField("พื้นที่ / ไลน์", max_length=120, blank=True)
    note = models.TextField("หมายเหตุ", blank=True)
    is_active = models.BooleanField("ใช้งานอยู่", default=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "เครื่องจักร"
        verbose_name_plural = "เครื่องจักร"
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} · {self.name}"

    def get_absolute_url(self):
        return f"/maintenance/machine.html?code={self.code}"

    def report_url(self):
        """Path of the "report a problem" page for this machine (the QR sticker)."""
        return f"/maintenance/new.html?machine={self.code}"


class Ticket(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "รอรับงาน"
        ACCEPTED = "accepted", "รับงานแล้ว"
        IN_PROGRESS = "in_progress", "กำลังซ่อม"
        WAITING_PARTS = "waiting_parts", "รออะไหล่"
        DONE = "done", "ซ่อมเสร็จ รอตรวจรับ"
        CLOSED = "closed", "ปิดงานแล้ว"
        CANCELLED = "cancelled", "ยกเลิก"

    # Still on the technician side.
    OPEN = [Status.NEW, Status.ACCEPTED, Status.IN_PROGRESS, Status.WAITING_PARTS]
    # Not finished yet (includes waiting for the reporter to verify).
    ACTIVE = OPEN + [Status.DONE]
    FINISHED = [Status.CLOSED, Status.CANCELLED]

    class Priority(models.IntegerChoices):
        LOW = 1, "ต่ำ"
        NORMAL = 2, "ปกติ"
        HIGH = 3, "สูง"
        URGENT = 4, "ด่วนมาก (เครื่องหยุด)"

    number = models.CharField("เลขที่ใบแจ้ง", max_length=20, unique=True, editable=False)
    title = models.CharField("อาการ / ปัญหา", max_length=150)
    description = models.TextField("รายละเอียด", blank=True)
    machine = models.ForeignKey(
        Machine, on_delete=models.PROTECT, null=True, blank=True, related_name="tickets", verbose_name="เครื่อง"
    )
    location = models.CharField("พื้นที่", max_length=120, blank=True)
    priority = models.PositiveSmallIntegerField("ความเร่งด่วน", choices=Priority.choices, default=Priority.NORMAL)
    status = models.CharField("สถานะ", max_length=20, choices=Status.choices, default=Status.NEW, db_index=True)

    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="tickets_reported", verbose_name="ผู้แจ้ง"
    )
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tickets_assigned",
        verbose_name="ช่างผู้รับผิดชอบ",
    )
    due_date = models.DateField("กำหนดเสร็จ", null=True, blank=True)

    created_at = models.DateTimeField("แจ้งเมื่อ", default=timezone.now, db_index=True)
    updated_at = models.DateTimeField("อัปเดตล่าสุด", auto_now=True)
    accepted_at = models.DateTimeField("รับงานเมื่อ", null=True, blank=True)
    started_at = models.DateTimeField("เริ่มซ่อมเมื่อ", null=True, blank=True)
    done_at = models.DateTimeField("ซ่อมเสร็จเมื่อ", null=True, blank=True)
    closed_at = models.DateTimeField("ปิดงานเมื่อ", null=True, blank=True)

    # Completion report, filled by the technician.
    cause = models.TextField("สาเหตุ", blank=True)
    action_taken = models.TextField("สิ่งที่แก้ไข", blank=True)
    parts_used = models.TextField("อะไหล่ที่ใช้", blank=True)
    work_minutes = models.PositiveIntegerField("เวลาที่ใช้ซ่อม (นาที)", null=True, blank=True)

    reopen_count = models.PositiveSmallIntegerField("จำนวนครั้งที่ถูกส่งกลับ", default=0)

    cost = models.DecimalField("ค่าใช้จ่าย (บาท)", max_digits=12, decimal_places=2, null=True, blank=True)
    # Set only for work recorded after the fact (the log form); normal tickets keep null.
    work_date = models.DateField("วันที่ทำ", null=True, blank=True, db_index=True)

    attachments = GenericRelation(Attachment)

    class Meta:
        verbose_name = "ใบแจ้งซ่อม"
        verbose_name_plural = "ใบแจ้งซ่อม"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "assignee"]), models.Index(fields=["reporter", "status"])]

    def __str__(self):
        return f"{self.number} {self.title}"

    def get_absolute_url(self):
        return f"/maintenance/ticket.html?no={self.number}"

    @property
    def place(self) -> str:
        if self.machine_id:
            return str(self.machine)
        return self.location or "-"

    @property
    def is_log(self) -> bool:
        return self.work_date is not None

    @property
    def is_open(self) -> bool:
        return self.status in self.OPEN

    @property
    def is_active(self) -> bool:
        return self.status in self.ACTIVE

    @property
    def is_overdue(self) -> bool:
        return bool(self.due_date and self.status in self.OPEN and self.due_date < timezone.localdate())

    @property
    def age_days(self) -> int:
        """Days since reported, until closed (or until now if still active)."""
        if self.is_active:
            end = timezone.now()
        else:
            end = self.closed_at or self.done_at or timezone.now()
        return max(0, (timezone.localdate(end) - timezone.localdate(self.created_at)).days)


class LogSheetHeading(models.Model):
    """Title and form number printed on top of every machine record sheet (one row, pk=1)."""

    title = models.CharField("ชื่อฟอร์ม", max_length=120, blank=True)
    form_no = models.CharField("เลขที่ฟอร์ม", max_length=40, blank=True)

    class Meta:
        verbose_name = "หัวใบประวัติเครื่อง"
        verbose_name_plural = "หัวใบประวัติเครื่อง"

    def __str__(self):
        return self.title or "หัวใบประวัติเครื่อง"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls) -> "LogSheetHeading":
        """The saved row, or an empty unsaved one."""
        return cls.objects.filter(pk=1).first() or cls(pk=1)


class TicketEvent(models.Model):
    """Timeline entry: status changes, assignments, comments, edits."""

    class Kind(models.TextChoices):
        CREATED = "created", "แจ้งซ่อม"
        STATUS = "status", "เปลี่ยนสถานะ"
        ASSIGNED = "assigned", "มอบหมายงาน"
        COMMENT = "comment", "ความคิดเห็น"
        EDITED = "edited", "แก้ไขข้อมูล"
        FILES = "files", "แนบไฟล์"

    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    from_status = models.CharField(max_length=20, choices=Ticket.Status.choices, blank=True)
    to_status = models.CharField(max_length=20, choices=Ticket.Status.choices, blank=True)
    text = models.CharField(max_length=200, blank=True, help_text="สรุปสั้นๆ ของเหตุการณ์")
    note = models.TextField(blank=True)
    # Machine-readable description for the frontend (translated there); `text`
    # stays as a Thai fallback. See maintenance/services.py for the codes.
    code = models.CharField(max_length=40, blank=True)
    params = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        verbose_name = "ประวัติใบแจ้งซ่อม"
        verbose_name_plural = "ประวัติใบแจ้งซ่อม"
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.ticket.number} {self.get_kind_display()}"
