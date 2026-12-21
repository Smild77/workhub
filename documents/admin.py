from django.contrib import admin

from .models import Category, Document, DocumentEvent, FormTemplate


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "prefix", "review_route", "is_active", "order"]
    list_filter = ["is_active"]
    search_fields = ["name", "prefix"]
    filter_horizontal = ["groups"]


@admin.register(FormTemplate)
class FormTemplateAdmin(admin.ModelAdmin):
    """Templates are imported and switched on through the documents pages (they are checked there):
    read-only here, so nobody swaps the file or the field list by hand."""

    list_display = ["code", "revision", "name", "category", "kind", "status", "activated_at"]
    list_filter = ["status", "kind", "category"]
    search_fields = ["code", "name"]

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class DocumentEventInline(admin.TabularInline):
    model = DocumentEvent
    extra = 0
    can_delete = False
    readonly_fields = ["created_at", "actor", "kind", "code", "params", "note"]

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    """Documents are made and moved by the workflow, not by hand: read-only here."""

    list_display = ["number", "title", "category", "status", "requester", "doc_date", "amount"]
    list_filter = ["status", "category"]
    search_fields = ["number", "title"]
    date_hierarchy = "doc_date"
    inlines = [DocumentEventInline]

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
