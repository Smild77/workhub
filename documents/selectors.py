"""Reads for the documents API: who sees what, filtered lists, dashboard numbers
and the dicts the API returns (`actions` come from services)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db.models import Count, Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone

from core.models import Level
from core.permissions import get_level
from core.templatetags.workhub import display_name
from reviews import selectors as review_selectors
from reviews import services as review_services
from reviews.models import ReviewRequest

from . import services
from .models import MODULE, Category, Document, FormTemplate

S = Document.Status
SCOPES = ("mine", "all")


def _invalid(message, code, field):
    return ValidationError(message, code=code, params={"field": field})


def _person(user) -> dict | None:
    return {"id": user.pk, "name": display_name(user)} if user else None


def _money(value: Decimal | None) -> str | None:
    return None if value is None else f"{value:.2f}"


# --- Fetching ----------------------------------------------------------------------------------------------


def document_queryset():
    return Document.objects.select_related("category", "template", "requester", "review")


def get_document(number: str) -> Document:
    return get_object_or_404(document_queryset(), number=number)


def get_visible_document(number: str, user) -> Document:
    """404 (not 403) for a document the user may not see: never confirm that a number exists."""
    doc = get_document(number)
    if not services.can_view(user, doc):
        raise Http404
    return doc


def visible_queryset(user):
    """Everything this user may open (docs/DOCUMENTS.md §5), as a queryset."""
    level = get_level(user, MODULE)
    qs = document_queryset()
    if level >= Level.MANAGE:
        return qs
    if level < Level.VIEW:
        return qs.none()
    mine = Q(requester=user) | Q(created_by=user)
    in_group = Q(category_id__in=Category.objects.filter(groups__in=user.groups.all()).values("pk")) & ~Q(
        status=S.DRAFT  # somebody else's draft is not for the group to see
    )
    cond = mine | in_group
    if get_level(user, "review") >= Level.VIEW:  # the reviewers of a document may open it
        cond |= Q(review_id__in=review_selectors.visible_queryset(user).values("pk"))
    return qs.filter(cond)


# --- Lists -------------------------------------------------------------------------------------------------------


def _date(value, field) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _invalid("Use YYYY-MM-DD", "invalid_date", field) from None


def document_list(user, *, scope="mine", date_from="", date_to="", category=None, template="", status="", q=""):
    if scope not in SCOPES:
        raise _invalid("scope must be mine or all", "invalid_choice", "scope")
    qs = visible_queryset(user)
    if scope == "mine":
        qs = qs.filter(Q(requester=user) | Q(created_by=user))
    if status:
        if status not in S.values:
            raise _invalid("Unknown status", "invalid_choice", "status")
        qs = qs.filter(status=status)
    start, end = _date(date_from, "date_from"), _date(date_to, "date_to")
    if start:
        qs = qs.filter(doc_date__gte=start)
    if end:
        qs = qs.filter(doc_date__lte=end)
    if category:
        qs = qs.filter(category_id=category)
    if template:
        qs = qs.filter(template__code__iexact=template)
    for token in (q or "").split():
        qs = qs.filter(
            Q(number__icontains=token)
            | Q(title__icontains=token)
            | Q(requester__first_name__icontains=token)
            | Q(requester__last_name__icontains=token)
            | Q(requester__username__icontains=token)
        )
    return qs.order_by("-doc_date", "-number")


def _category_ref(c: Category) -> dict:
    return {"id": c.pk, "name": c.name, "prefix": c.prefix}


def _template_ref(t: FormTemplate) -> dict:
    return {"id": t.pk, "code": t.code, "name": t.name, "revision": t.revision, "kind": t.kind}


def document_items(docs: list[Document], user) -> list[dict]:
    """The rows of a list page, in a constant number of queries however many rows there are:
    the reviews (with steps and assignments) and the user's view scope are loaded once."""
    review_ids = {d.review_id for d in docs if d.review_id}
    reviews = {r.pk: r for r in review_selectors.request_queryset().filter(pk__in=review_ids)} if review_ids else {}
    for d in docs:
        if d.review_id and d.review_id in reviews:
            d.review = reviews[d.review_id]  # same review, now with its steps and assignments
    scope = services.ViewScope(user, docs)
    return [document_item(d, user, with_waiting=True, scope=scope, prefetched=True) for d in docs]


def document_item(
    doc: Document, user, *, with_waiting: bool = False, scope: services.ViewScope | None = None, prefetched: bool = False
) -> dict:
    """One row of a list. `with_waiting`: who an in-review document is waiting on, taken from its
    review (`prefetched`: the review already has its steps and assignments, see `document_items`;
    otherwise it costs a few queries per row)."""
    waiting = None
    if with_waiting and doc.status == S.IN_REVIEW and doc.review_id:
        summary = review_summary(doc.review, fetch=not prefetched)
        waiting = {
            "current_step": summary["current_step"],
            "waiting_on": summary["waiting_on"],
            "waiting_since": summary["waiting_since"],
        }
    return {
        "number": doc.number,
        "title": doc.title,
        "status": doc.status,
        "category": _category_ref(doc.category),
        "template": _template_ref(doc.template),
        "requester": _person(doc.requester),
        "department": doc.department,
        "doc_date": doc.doc_date,
        "amount": _money(doc.amount),
        "review": {"number": doc.review.number, "status": doc.review.status} if doc.review_id else None,
        "waiting": waiting,
        "created_at": doc.created_at,
        "updated_at": doc.updated_at,
        "submitted_at": doc.submitted_at,
        "actions": services.action_keys(user, doc, scope),
    }


def review_summary(review: ReviewRequest | None, fetch: bool = True) -> dict | None:
    if review is None:
        return None
    if fetch:
        review = review_selectors.get_request(review.number)  # with steps and assignments
    active = next((s for s in review_services.ordered_steps(review) if s.status == "active"), None)
    waiting = review.status == ReviewRequest.Status.IN_REVIEW and active is not None
    return {
        "number": review.number,
        "status": review.status,
        "version": review.version,
        "current_step": {"order": active.order, "name": active.name} if active and review.is_active else None,
        "waiting_on": [display_name(a.reviewer) for a in active.assignments.all() if a.decision == "pending"] if waiting else [],
        "waiting_since": active.started_at if waiting else None,
        "url": review.get_absolute_url(),
    }


def document_detail(doc: Document, user) -> dict:
    out = document_item(doc, user)
    out.update(
        data=doc.data,
        template={**_template_ref(doc.template), "fields": doc.template.fields, "amount_field": doc.template.amount_field},
        review=review_summary(doc.review),
        created_by=_person(doc.created_by),
        events=[
            {
                "kind": e.kind,
                "code": e.code,
                "params": e.params,
                "actor": display_name(e.actor) if e.actor_id else None,
                "note": e.note,
                "created_at": e.created_at,
            }
            for e in doc.events.select_related("actor")
        ],
    )
    return out


def dashboard(user) -> dict:
    today = timezone.localdate()
    visible = visible_queryset(user)
    mine = visible.filter(Q(requester=user) | Q(created_by=user))
    month = visible.filter(status__in=Document.COMPLETED, doc_date__year=today.year, doc_date__month=today.month)
    totals = month.aggregate(n=Count("pk"), total=Sum("amount"))
    return {
        "today": today,
        "my_drafts": mine.filter(status=S.DRAFT).count(),
        "my_changes": mine.filter(status=S.CHANGES).count(),
        "in_review": visible.filter(status=S.IN_REVIEW).count(),
        "approved_this_month": totals["n"] or 0,
        "amount_this_month": _money(totals["total"] or Decimal(0)),
    }


# --- Templates -----------------------------------------------------------------------------------------------------


def get_template(template_id: int) -> FormTemplate:
    return get_object_or_404(FormTemplate.objects.select_related("category", "created_by"), pk=template_id)


def get_visible_template(template_id: int, user) -> FormTemplate:
    """MANAGE: any. Others: an active template, or one that a document they may open was made with."""
    tpl = get_template(template_id)
    if get_level(user, MODULE) >= Level.MANAGE or (tpl.status == FormTemplate.Status.ACTIVE and tpl.category.is_active):
        return tpl
    if visible_queryset(user).filter(template=tpl).exists():
        return tpl
    raise Http404


def template_item(tpl: FormTemplate) -> dict:
    return {
        "id": tpl.pk,
        "category": _category_ref(tpl.category),
        "code": tpl.code,
        "name": tpl.name,
        "revision": tpl.revision,
        "kind": tpl.kind,
        "status": tpl.status,
        "amount_field": tpl.amount_field,
        "field_count": len(tpl.fields),
        "warnings": tpl.warnings,
        "created_by": _person(tpl.created_by),
        "created_at": tpl.created_at,
        "activated_at": tpl.activated_at,
    }


def template_detail(tpl: FormTemplate) -> dict:
    return {**template_item(tpl), "fields": tpl.fields}


def template_groups(user, show_all: bool = False) -> list[dict]:
    """[{"category", "templates"}]: USE sees the active templates (MANAGE with all=1 every revision);
    people who can only VIEW get nothing to start a document from."""
    level = get_level(user, MODULE)
    if level < Level.USE:
        return []
    qs = FormTemplate.objects.select_related("category", "created_by")
    if not (show_all and level >= Level.MANAGE):
        qs = qs.filter(status=FormTemplate.Status.ACTIVE, category__is_active=True)
    groups: dict[int, dict] = {}
    for tpl in qs.order_by("category__order", "category__name", "code", "-revision"):
        group = groups.setdefault(tpl.category_id, {"category": _category_ref(tpl.category), "templates": []})
        group["templates"].append(template_item(tpl))
    return list(groups.values())


# --- Categories ------------------------------------------------------------------------------------------------------


def get_category(category_id: int) -> Category:
    return get_object_or_404(Category.objects.select_related("review_route").prefetch_related("groups"), pk=category_id)


def get_category_or_none(category_id: int) -> Category:
    """For a form field: an unknown id is a 400 on that field, not a 404 of the URL."""
    category = Category.objects.filter(pk=category_id).first()
    if category is None:
        raise _invalid("Unknown category", "category_not_found", "category_id")
    return category


def category_options() -> dict:
    """Groups and review routes to pick from on the category form (documents MANAGE only,
    so a documents manager does not also need review access to set a category up)."""
    from reviews.models import ReviewRoute

    return {
        "groups": [{"id": g.pk, "name": g.name} for g in Group.objects.order_by("name")],
        "routes": [{"id": r.pk, "name": r.name, "is_active": r.is_active} for r in ReviewRoute.objects.order_by("name")],
    }


def category_list(user, show_all: bool = False):
    qs = Category.objects.select_related("review_route").prefetch_related("groups")
    if not (show_all and get_level(user, MODULE) >= Level.MANAGE):
        qs = qs.filter(is_active=True)
    return qs.order_by("order", "name")


def category_out(c: Category, user) -> dict:
    manage = get_level(user, MODULE) >= Level.MANAGE
    return {
        **_category_ref(c),
        "is_active": c.is_active,
        "order": c.order,
        "needs_review": bool(c.review_route_id),  # everybody: the form says whether (and through which route) sending starts a review
        "review_route_name": c.review_route.name if c.review_route_id else "",
        "review_route": {"id": c.review_route_id, "name": c.review_route.name} if manage and c.review_route_id else None,
        "groups": [{"id": g.pk, "name": g.name} for g in c.groups.all()] if manage else [],
        "has_documents": c.documents.exists() if manage else False,
    }
