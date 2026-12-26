from django.contrib import admin

from .models import LogSheetHeading, Machine, Ticket, TicketEvent


@admin.register(Machine)
class MachineAdmin(admin.ModelAdmin):
    list_display = ["code", "name", "location", "is_active"]
    list_filter = ["is_active", "location"]
    search_fields = ["code", "name", "location"]


class TicketEventInline(admin.TabularInline):
    model = TicketEvent
    extra = 0
    readonly_fields = ["created_at", "actor", "kind", "from_status", "to_status", "code", "params", "text", "note"]
    can_delete = False


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = ["number", "title", "machine", "status", "priority", "reporter", "assignee", "cost", "created_at"]
    list_filter = ["status", "priority", "machine", "work_date"]
    search_fields = ["number", "title", "description"]
    raw_id_fields = ["reporter", "assignee", "machine"]
    readonly_fields = ["number", "created_at", "updated_at"]
    inlines = [TicketEventInline]

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        # A date of work makes a ticket a log, which would lock a normal ticket's workflow.
        if obj is None or not obj.is_log:
            return [*fields, "work_date"]
        return fields


@admin.register(LogSheetHeading)
class LogSheetHeadingAdmin(admin.ModelAdmin):
    list_display = ["__str__", "title", "form_no"]

    def has_add_permission(self, request):
        return super().has_add_permission(request) and not LogSheetHeading.objects.exists()
