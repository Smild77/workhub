from django.contrib import admin

from .models import (
    ReviewAssignment,
    ReviewDelegate,
    ReviewEvent,
    ReviewRequest,
    ReviewRoute,
    ReviewStep,
    RouteStep,
)


class RouteStepInline(admin.TabularInline):
    model = RouteStep
    extra = 1
    ordering = ["order"]
    filter_horizontal = ["reviewers"]


@admin.register(ReviewRoute)
class ReviewRouteAdmin(admin.ModelAdmin):
    list_display = ["name", "is_active", "step_count"]
    list_filter = ["is_active"]
    search_fields = ["name"]
    inlines = [RouteStepInline]

    @admin.display(description="จำนวนขั้น")
    def step_count(self, obj):
        return obj.steps.count()


class ReviewAssignmentInline(admin.TabularInline):
    model = ReviewAssignment
    extra = 0
    can_delete = False
    readonly_fields = ["reviewer", "decision", "decided_by", "decided_at", "version_seen", "comment"]

    def has_add_permission(self, request, obj=None):
        return False


class ReviewEventInline(admin.TabularInline):
    model = ReviewEvent
    extra = 0
    can_delete = False
    readonly_fields = ["created_at", "actor", "kind", "code", "params", "version", "note"]

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(ReviewRequest)
class ReviewRequestAdmin(admin.ModelAdmin):
    """Requests are made and moved by the workflow, not by hand: read-only here."""

    list_display = ["number", "title", "status", "submitter", "current_step", "version", "created_at"]
    list_filter = ["status", "route"]
    search_fields = ["number", "title"]
    inlines = [ReviewEventInline]

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields] + ["number"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ReviewStep)
class ReviewStepAdmin(admin.ModelAdmin):
    list_display = ["request", "order", "name", "rule", "status", "started_at"]
    list_filter = ["status", "rule"]
    inlines = [ReviewAssignmentInline]

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ReviewDelegate)
class ReviewDelegateAdmin(admin.ModelAdmin):
    list_display = ["user", "delegate", "start_date", "end_date", "cancelled_at"]
    list_filter = ["cancelled_at"]
    raw_id_fields = ["user", "delegate", "created_by"]
    date_hierarchy = "start_date"
