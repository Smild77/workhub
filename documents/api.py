"""
/api/documents/* - documents, templates and categories. Thin: parse input, call
services (writes) or selectors (reads), return schemas. Every document carries
`actions`, the keys of what the current user may do with it right now.
"""

from urllib.parse import quote

from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse
from ninja import Form, Router

from core.api import _send_file
from core.api_utils import paginate
from core.models import Level
from core.permissions import require_level

from . import selectors, services
from .models import MODULE, FormTemplate
from .schemas import (
    CategoryOptionsOut,
    CancelIn,
    CategoryIn,
    CategoryOut,
    CategoryPatchIn,
    DashboardOut,
    DocumentCreateIn,
    DocumentDetail,
    DocumentPage,
    DocumentPatchIn,
    SubmitIn,
    TemplateDetail,
    TemplateGroupOut,
    TemplateImportIn,
    TemplatePatchIn,
    TemplateTestIn,
)

router = Router(tags=["documents"])

VIEW, USE, MANAGE = Level.VIEW, Level.USE, Level.MANAGE


def _detail(request, number: str) -> dict:
    return selectors.document_detail(selectors.get_document(number), request.user)


def _visible(request, number: str):
    return selectors.get_visible_document(number, request.user)


def _file_response(data: bytes, filename: str, content_type: str) -> HttpResponse:
    response = HttpResponse(data, content_type=content_type)
    ascii_name = "".join(c if c.isascii() and c not in '"\\;' else "_" for c in filename)
    response["Content-Disposition"] = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
    response["Cache-Control"] = "no-store"
    return response


# --- Dashboard / documents ---------------------------------------------------------------------------------------


@router.get("/dashboard", response=DashboardOut)
@require_level(MODULE, VIEW)
def dashboard(request):
    return selectors.dashboard(request.user)


@router.get("/documents", response=DocumentPage)
@require_level(MODULE, VIEW)
def list_documents(
    request,
    scope: str = "mine",
    date_from: str = "",
    date_to: str = "",
    category: int | None = None,
    template: str = "",
    status: str = "",
    q: str = "",
    page: int = 1,
    size: int = 25,
):
    qs = selectors.document_list(
        request.user,
        scope=scope,
        date_from=date_from,
        date_to=date_to,
        category=category,
        template=template,
        status=status,
        q=q,
    )
    result = paginate(qs, page, size)
    result["items"] = selectors.document_items(result["items"], request.user)
    return result


@router.post("/documents", response={201: DocumentDetail})
@require_level(MODULE, USE)
def create_document(request, payload: DocumentCreateIn):
    template = FormTemplate.objects.filter(pk=payload.template_id).first()
    if template is None:
        raise ValidationError("Unknown template", code="template_inactive", params={"field": "template_id"})
    doc = services.create_draft(
        request.user,
        template,
        title=payload.title,
        doc_date=payload.doc_date,
        data=payload.data,
        department=payload.department,
        http_request=request,
    )
    return 201, _detail(request, doc.number)


@router.get("/documents/{number}", response=DocumentDetail)
@require_level(MODULE, VIEW)
def get_document(request, number: str):
    return selectors.document_detail(_visible(request, number), request.user)


@router.patch("/documents/{number}", response=DocumentDetail)
@require_level(MODULE, USE)
def edit_document(request, number: str, payload: DocumentPatchIn):
    doc = _visible(request, number)
    given = payload.dict(exclude_unset=True)
    services.update_draft(
        request.user,
        doc,
        updated_at=payload.updated_at,
        title=given.get("title"),
        doc_date=given.get("doc_date"),
        department=given.get("department"),
        data=given.get("data"),
        http_request=request,
    )
    return _detail(request, number)


@router.post("/documents/{number}/submit", response=DocumentDetail)
@require_level(MODULE, USE)
def submit_document(request, number: str, payload: SubmitIn):
    doc = _visible(request, number)
    services.submit(request.user, doc, updated_at=payload.updated_at, note=payload.note, http_request=request)
    return _detail(request, number)


@router.post("/documents/{number}/cancel", response=DocumentDetail)
@require_level(MODULE, USE)
def cancel_document(request, number: str, payload: CancelIn | None = None):
    doc = _visible(request, number)
    services.cancel(request.user, doc, note=payload.note if payload else "", http_request=request)
    return _detail(request, number)


@router.delete("/documents/{number}", response={204: None})
@require_level(MODULE, USE)
def delete_document(request, number: str):
    services.delete_draft(request.user, _visible(request, number), http_request=request)
    return 204, None


@router.get("/documents/{number}/file")
@require_level(MODULE, VIEW)
def download_document(request, number: str):
    data, filename, content_type = services.render_file(request.user, _visible(request, number), http_request=request)
    return _file_response(data, filename, content_type)


# --- Templates ----------------------------------------------------------------------------------------------------------


@router.get("/templates", response=list[TemplateGroupOut])
@require_level(MODULE, VIEW)
def list_templates(request, all: int = 0):
    return selectors.template_groups(request.user, bool(all))


@router.post("/templates", response={201: TemplateDetail})
@require_level(MODULE, MANAGE)
def import_template(request, payload: Form[TemplateImportIn]):
    category = selectors.get_category_or_none(payload.category_id)
    tpl = services.import_template(
        request.user,
        category=category,
        code=payload.code,
        name=payload.name,
        file=request.FILES.get("file"),
        http_request=request,
    )
    return 201, selectors.template_detail(selectors.get_template(tpl.pk))


@router.get("/templates/{template_id}", response=TemplateDetail)
@require_level(MODULE, VIEW)
def get_template(request, template_id: int):
    return selectors.template_detail(selectors.get_visible_template(template_id, request.user))


@router.patch("/templates/{template_id}", response=TemplateDetail)
@require_level(MODULE, MANAGE)
def edit_template(request, template_id: int, payload: TemplatePatchIn):
    tpl = selectors.get_template(template_id)
    services.update_template(request.user, tpl, payload.dict(exclude_unset=True), http_request=request)
    return selectors.template_detail(selectors.get_template(template_id))


@router.post("/templates/{template_id}/activate", response=TemplateDetail)
@require_level(MODULE, MANAGE)
def activate_template(request, template_id: int):
    services.activate(request.user, selectors.get_template(template_id), http_request=request)
    return selectors.template_detail(selectors.get_template(template_id))


@router.post("/templates/{template_id}/retire", response=TemplateDetail)
@require_level(MODULE, MANAGE)
def retire_template(request, template_id: int):
    services.retire(request.user, selectors.get_template(template_id), http_request=request)
    return selectors.template_detail(selectors.get_template(template_id))


@router.post("/templates/{template_id}/test")
@require_level(MODULE, MANAGE)
def test_template(request, template_id: int, payload: TemplateTestIn | None = None):
    tpl = selectors.get_template(template_id)
    data, filename, content_type = services.test_render(
        request.user, tpl, payload.values if payload else {}, http_request=request
    )
    return _file_response(data, filename, content_type)


@router.get("/templates/{template_id}/source")
@require_level(MODULE, MANAGE)
def template_source(request, template_id: int):
    tpl = selectors.get_template(template_id)
    try:
        return _send_file(tpl.source, f"{tpl.code}-rev{tpl.revision}.{tpl.kind}", inline=False)
    except FileNotFoundError as exc:
        raise Http404 from exc


# --- Categories ---------------------------------------------------------------------------------------------------------------


@router.get("/category-options", response=CategoryOptionsOut)
@require_level(MODULE, MANAGE)
def category_options(request):
    return selectors.category_options()


@router.get("/categories", response=list[CategoryOut])
@require_level(MODULE, VIEW)
def list_categories(request, all: int = 0):
    return [selectors.category_out(c, request.user) for c in selectors.category_list(request.user, bool(all))]


@router.post("/categories", response={201: CategoryOut})
@require_level(MODULE, MANAGE)
def create_category(request, payload: CategoryIn):
    category = services.create_category(request.user, payload.dict(), http_request=request)
    return 201, selectors.category_out(selectors.get_category(category.pk), request.user)


@router.patch("/categories/{category_id}", response=CategoryOut)
@require_level(MODULE, MANAGE)
def edit_category(request, category_id: int, payload: CategoryPatchIn):
    category = selectors.get_category(category_id)
    data = payload.dict(exclude_unset=True)
    for name in ("name", "prefix", "group_ids", "is_active", "order"):  # null is not a value for these
        if name in data and data[name] is None:
            del data[name]
    services.update_category(request.user, category, data, http_request=request)
    return selectors.category_out(selectors.get_category(category_id), request.user)
