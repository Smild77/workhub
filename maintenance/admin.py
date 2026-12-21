from django.contrib import admin

from .models import Machine, Ticket, TicketEvent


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
    list_display = ["number", "title", "machine", "status", "priority", "reporter", "assignee", "created_at"]
    list_filter = ["status", "priority", "machine"]
    search_fields = ["number", "title", "description"]
    raw_id_fields = ["reporter", "assignee", "machine"]
    readonly_fields = ["number", "created_at", "updated_at"]
    inlines = [TicketEventInline]
