from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin as BaseGroupAdmin
from django.contrib.auth.models import Group

from .models import Attachment, AuditLog, JobRun, ModuleAccess, Notification, Profile


class ModuleAccessInline(admin.TabularInline):
    model = ModuleAccess
    extra = 0
    verbose_name = "สิทธิ์ในหมวด"
    verbose_name_plural = (
        "สิทธิ์ในแต่ละหมวด — ไม่เห็นหมวดนี้ / ดูอย่างเดียว / ใช้งาน / ผู้ดูแลหมวด "
        "(คนที่อยู่หลายกลุ่มจะได้สิทธิ์สูงสุดของทุกกลุ่ม)"
    )


admin.site.unregister(Group)


@admin.register(Group)
class GroupAdmin(BaseGroupAdmin):
    inlines = [ModuleAccessInline]
    # Django's own model permissions only matter for people who use this admin
    # (Staff). Tucked away so nobody confuses them with the module levels below.
    fieldsets = [
        (None, {"fields": ["name"]}),
        (
            "สิทธิ์เข้าหน้าตั้งค่าระบบ (เฉพาะคนที่ติ๊ก Staff status — คนทั่วไปไม่ต้องตั้ง)",
            {"classes": ["collapse"], "fields": ["permissions"]},
        ),
    ]
    list_display = ["name", "member_count", "access_summary"]

    @admin.display(description="จำนวนคน")
    def member_count(self, obj):
        return obj.user_set.count()

    @admin.display(description="สิทธิ์")
    def access_summary(self, obj):
        return ", ".join(f"{a.get_module_display()}: {a.get_level_display()}" for a in obj.module_access.all())


@admin.register(ModuleAccess)
class ModuleAccessAdmin(admin.ModelAdmin):
    list_display = ["group", "module", "level"]
    list_filter = ["module", "level"]
    list_editable = ["level"]


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ["created_at", "recipient", "message", "is_read"]
    list_filter = ["is_read", "module"]
    search_fields = ["message", "recipient__username"]
    raw_id_fields = ["recipient", "actor"]


@admin.register(Attachment)
class AttachmentAdmin(admin.ModelAdmin):
    list_display = ["created_at", "original_name", "module", "kind", "size", "uploaded_by"]
    list_filter = ["module", "kind"]
    search_fields = ["original_name"]
    raw_id_fields = ["uploaded_by"]


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ["created_at", "actor", "acting_admin_username", "module", "action", "message", "ip_address"]
    list_filter = ["module", "action"]
    search_fields = ["message", "object_repr", "actor__username", "acting_admin_username"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(JobRun)
class JobRunAdmin(admin.ModelAdmin):
    """Read-only: shows when each scheduled job last ran."""

    list_display = ["name", "last_status", "last_started_at", "last_finished_at", "run_count"]
    readonly_fields = ["name", "last_started_at", "last_finished_at", "last_status", "last_error", "run_count"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    """Per-user settings. The signature file is changed by its owner on the profile page."""

    list_display = ["user", "department", "language"]
    list_filter = ["language"]
    search_fields = ["user__username", "user__first_name", "user__last_name", "department"]
    raw_id_fields = ["user"]
    exclude = ["signature"]
