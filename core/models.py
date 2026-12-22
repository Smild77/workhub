import hashlib
import os
import secrets
import uuid

from django.conf import settings
from django.contrib.auth.models import Group
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.urls import reverse
from django.utils import timezone

from .registry import module_choices


class Level(models.IntegerChoices):
    """Access level a group has inside one module. Higher includes lower."""

    NONE = 0, "ไม่เห็นหมวดนี้"
    VIEW = 1, "ดูอย่างเดียว"
    USE = 2, "ใช้งาน"
    MANAGE = 3, "ผู้ดูแลหมวด"


LEVEL_HELP = {
    Level.NONE: "เมนูหมวดนี้จะไม่แสดง เข้าลิงก์ตรงก็เข้าไม่ได้",
    Level.VIEW: "เปิดดูรายการและรายละเอียดได้ แต่สร้างหรือแก้ไขอะไรไม่ได้",
    Level.USE: "สร้างรายการและทำงานในส่วนของตัวเองได้ (เช่น แจ้งซ่อม รับงานซ่อม)",
    Level.MANAGE: "ทำได้ทุกอย่างในหมวด รวมถึงมอบหมายงานและตั้งค่าของหมวด",
}


class ModuleAccess(models.Model):
    """What one group (แผนก/ทีม) may do inside one module."""

    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="module_access", verbose_name="กลุ่ม")
    module = models.CharField("หมวด", max_length=40, choices=module_choices)
    level = models.PositiveSmallIntegerField("ระดับสิทธิ์", choices=Level.choices, default=Level.VIEW)

    class Meta:
        verbose_name = "สิทธิ์ของกลุ่มในหมวด"
        verbose_name_plural = "สิทธิ์ของกลุ่มในหมวด"
        constraints = [models.UniqueConstraint(fields=["group", "module"], name="unique_group_module")]
        ordering = ["group__name", "module"]

    def __str__(self):
        return f"{self.group} · {self.get_module_display()} · {self.get_level_display()}"


class Notification(models.Model):
    """In-app notification shown under the bell."""

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications", verbose_name="ผู้รับ"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="ผู้กระทำ",
    )
    module = models.CharField("หมวด", max_length=40, blank=True)
    # `code` + `params` let the frontend show the message in the reader's language
    # (key "notifications.<code>" in th.json/en.json). `message` is the fallback text.
    code = models.CharField("รหัสข้อความ", max_length=80, blank=True)
    params = models.JSONField("ค่าในข้อความ", default=dict, blank=True)
    message = models.CharField("ข้อความ", max_length=255)
    url = models.CharField("ลิงก์", max_length=255, blank=True)
    is_read = models.BooleanField("อ่านแล้ว", default=False, db_index=True)
    created_at = models.DateTimeField("เวลา", default=timezone.now, db_index=True)

    class Meta:
        verbose_name = "การแจ้งเตือน"
        verbose_name_plural = "การแจ้งเตือน"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["recipient", "is_read"])]

    def __str__(self):
        return self.message


def attachment_upload_to(instance, filename):
    _, ext = os.path.splitext(filename)
    now = timezone.now()
    module = instance.module or "misc"
    return f"attachments/{module}/{now:%Y/%m}/{uuid.uuid4().hex}{ext.lower()}"


class Attachment(models.Model):
    """
    A file attached to anything (a repair ticket, later a document, ...).

    Files are never served directly; downloads go through a view that checks
    the user's level in `module` first.
    """

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    content_object = GenericForeignKey("content_type", "object_id")

    module = models.CharField("หมวด", max_length=40)
    kind = models.CharField("ประเภท", max_length=30, blank=True, help_text="เช่น before / after / report")
    file = models.FileField("ไฟล์", upload_to=attachment_upload_to, max_length=255)
    original_name = models.CharField("ชื่อไฟล์เดิม", max_length=255)
    size = models.PositiveBigIntegerField("ขนาด (ไบต์)", default=0)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+", verbose_name="ผู้อัปโหลด"
    )
    created_at = models.DateTimeField("เวลา", default=timezone.now)

    class Meta:
        verbose_name = "ไฟล์แนบ"
        verbose_name_plural = "ไฟล์แนบ"
        ordering = ["created_at"]
        indexes = [models.Index(fields=["content_type", "object_id"])]

    def __str__(self):
        return self.original_name

    @property
    def extension(self) -> str:
        return os.path.splitext(self.original_name)[1].lower().lstrip(".")

    @property
    def is_image(self) -> bool:
        return self.extension in {"jpg", "jpeg", "png", "gif", "webp"}

    def get_absolute_url(self):
        return f"/api/files/{self.pk}"


class AuditLog(models.Model):
    """Who did what, when. Written by core.services.audit(); never edited."""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="ผู้กระทำ",
    )
    # Set when an administrator did this while using the site as `actor` (core/view_as.py).
    # The username is kept as text so it survives the account being deleted.
    acting_admin = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="ผู้ดูแลที่ทำแทน",
    )
    acting_admin_username = models.CharField("ชื่อผู้ใช้ของผู้ดูแลที่ทำแทน", max_length=150, blank=True)
    module = models.CharField("หมวด", max_length=40, blank=True, db_index=True)
    action = models.CharField("การกระทำ", max_length=40, db_index=True)
    message = models.CharField("รายละเอียด", max_length=500)
    content_type = models.ForeignKey(ContentType, on_delete=models.SET_NULL, null=True, blank=True)
    object_id = models.PositiveBigIntegerField(null=True, blank=True)
    object_repr = models.CharField("รายการ", max_length=200, blank=True)
    ip_address = models.GenericIPAddressField("IP", null=True, blank=True)
    created_at = models.DateTimeField("เวลา", default=timezone.now, db_index=True)

    class Meta:
        verbose_name = "ประวัติการใช้งาน"
        verbose_name_plural = "ประวัติการใช้งาน"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.actor} {self.action}"


class SystemSetting(models.Model):
    """A few values that must not change once the system is in use (e.g. the year mode
    of document numbers, saved when the first number is issued)."""

    key = models.CharField(max_length=40, unique=True)
    value = models.CharField(max_length=100)

    class Meta:
        verbose_name = "ค่าระบบที่ล็อกแล้ว"
        verbose_name_plural = "ค่าระบบที่ล็อกแล้ว"

    def __str__(self):
        return f"{self.key} = {self.value}"


class DocumentCounter(models.Model):
    """Running numbers for document numbers like MR-2612-0007."""

    key = models.CharField(max_length=40, unique=True)
    last_value = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "ตัวนับเลขเอกสาร"
        verbose_name_plural = "ตัวนับเลขเอกสาร"

    def __str__(self):
        return f"{self.key}: {self.last_value}"


def signature_upload_to(instance, filename):
    _, ext = os.path.splitext(filename)
    return f"signatures/{instance.user_id}/{uuid.uuid4().hex}{ext.lower()}"


class Profile(models.Model):
    """Per-user settings that Django's User doesn't have."""

    class Language(models.TextChoices):
        TH = "th", "ไทย"
        EN = "en", "English"

    class Theme(models.TextChoices):
        SYSTEM = "system", "ตามระบบ"
        LIGHT = "light", "สว่าง"
        DARK = "dark", "มืด"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    language = models.CharField("ภาษา", max_length=5, choices=Language.choices, default=Language.TH)
    # Only the owner and staff can fetch this file (see core.api). It appears on
    # printed documents that the person approved.
    theme = models.CharField("ธีม", max_length=10, choices=Theme.choices, default=Theme.SYSTEM)
    signature = models.ImageField("ลายเซ็น", upload_to=signature_upload_to, blank=True)
    # Printed on forms ("แผนก" of the requester); the person edits it on the profile page.
    department = models.CharField("แผนก", max_length=100, blank=True)
    # Set when an administrator creates the account or resets the password: until the person
    # picks their own password the API refuses everything else (see core.auth).
    must_change_password = models.BooleanField("ต้องเปลี่ยนรหัสผ่านก่อนใช้งาน", default=False)

    class Meta:
        verbose_name = "โปรไฟล์"
        verbose_name_plural = "โปรไฟล์"

    def __str__(self):
        return f"{self.user} profile"

    @classmethod
    def for_user(cls, user) -> "Profile":
        profile, _ = cls.objects.get_or_create(user=user)
        return profile


class ApiToken(models.Model):
    """Bearer token for scripts / other systems. Only the hash is stored."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="api_tokens")
    name = models.CharField("ชื่อ", max_length=80, help_text="ใช้ทำอะไร เช่น สคริปต์ดึงรายงาน")
    prefix = models.CharField(max_length=8, editable=False, help_text="8 ตัวแรก ไว้ดูว่าเป็น token ไหน")
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    created_at = models.DateTimeField(default=timezone.now)
    last_used_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    revoked = models.BooleanField(default=False)

    class Meta:
        verbose_name = "API token"
        verbose_name_plural = "API tokens"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user} · {self.name} ({self.prefix}…)"

    @staticmethod
    def hash(raw: str) -> str:
        return hashlib.sha256(raw.encode()).hexdigest()

    @classmethod
    def issue(cls, user, name: str, expires_at=None) -> tuple["ApiToken", str]:
        """Create a token. Returns (token, raw_value); the raw value is shown once."""
        raw = "wh_" + secrets.token_urlsafe(32)
        token = cls.objects.create(
            user=user, name=name, prefix=raw[3:11], token_hash=cls.hash(raw), expires_at=expires_at
        )
        return token, raw

    @property
    def is_valid(self) -> bool:
        return not self.revoked and (self.expires_at is None or self.expires_at > timezone.now())


class JobRun(models.Model):
    """When each scheduled job (core/jobs.py) last ran and how it went."""

    OK, ERROR, RUNNING = "ok", "error", "running"

    name = models.CharField(max_length=100, unique=True)
    last_started_at = models.DateTimeField(null=True, blank=True)
    last_finished_at = models.DateTimeField(null=True, blank=True)
    last_status = models.CharField(max_length=10, blank=True)  # ok / error / running
    last_error = models.TextField(blank=True)
    run_count = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "งานตามเวลา"
        verbose_name_plural = "งานตามเวลา"
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.last_status or 'never run'})"
