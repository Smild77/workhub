"""Input / output shapes of the documents API (see documents/api.py).
Money is always a string with two decimals ("1250.00"), never a float."""

from datetime import date, datetime
from typing import Any

from ninja import Schema
from pydantic import field_validator


def _blank_to_none(value):
    return None if isinstance(value, str) and not value.strip() else value


# --- Input ---------------------------------------------------------------------------------------


class DocumentCreateIn(Schema):
    template_id: int
    title: str = ""
    doc_date: date | None = None  # today when missing
    department: str | None = None  # the profile's department when missing
    data: dict[str, Any] = {}

    @field_validator("doc_date", mode="before")
    @classmethod
    def _blank(cls, v):
        return _blank_to_none(v)


class DocumentPatchIn(Schema):
    updated_at: datetime  # the value the page saw; a different one = 409
    title: str | None = None
    doc_date: date | None = None
    department: str | None = None
    data: dict[str, Any] | None = None


class SubmitIn(Schema):
    updated_at: datetime
    note: str = ""


class CancelIn(Schema):
    note: str = ""


class TemplateImportIn(Schema):
    """Multipart form fields of POST /templates (the file comes as "file")."""

    category_id: int
    code: str = ""
    name: str = ""


class TemplateFieldIn(Schema):
    name: str
    label: str | None = None
    required: bool | None = None
    help: str | None = None
    order: int | None = None


class TemplatePatchIn(Schema):
    name: str | None = None
    amount_field: str | None = None
    fields: list[TemplateFieldIn] | None = None


class TemplateTestIn(Schema):
    values: dict[str, Any] = {}


class OptionOut(Schema):
    id: int
    name: str


class RouteOptionOut(Schema):
    id: int
    name: str
    is_active: bool


class CategoryOptionsOut(Schema):
    groups: list[OptionOut]
    routes: list[RouteOptionOut]


class CategoryIn(Schema):
    name: str = ""
    prefix: str = ""
    group_ids: list[int] = []
    review_route_id: int | None = None
    is_active: bool = True
    order: int = 0


class CategoryPatchIn(Schema):
    name: str | None = None
    prefix: str | None = None
    group_ids: list[int] | None = None
    review_route_id: int | None = None
    is_active: bool | None = None
    order: int | None = None


# --- Output --------------------------------------------------------------------------------------


class PersonOut(Schema):
    id: int
    name: str


class CategoryRefOut(Schema):
    id: int
    name: str
    prefix: str


class TemplateRefOut(Schema):
    id: int
    code: str
    name: str
    revision: int
    kind: str


class FieldOut(Schema):
    name: str
    type: str
    options: list[str]
    label: str
    required: bool
    help: str
    row_group: str | None
    row: int | None
    column: str | None
    order: int


class TemplateInDocumentOut(TemplateRefOut):
    fields: list[FieldOut]
    amount_field: str


class ReviewRefOut(Schema):
    number: str
    status: str


class StepRefOut(Schema):
    order: int
    name: str


class ReviewSummaryOut(ReviewRefOut):
    version: int
    current_step: StepRefOut | None
    waiting_on: list[str]
    waiting_since: datetime | None
    url: str


class WaitingOut(Schema):
    current_step: StepRefOut | None
    waiting_on: list[str]
    waiting_since: datetime | None


class DocumentItem(Schema):
    number: str
    title: str
    status: str
    category: CategoryRefOut
    template: TemplateRefOut
    requester: PersonOut
    department: str
    doc_date: date
    amount: str | None
    review: ReviewRefOut | None
    waiting: WaitingOut | None = None  # lists only: who an in-review document waits on
    created_at: datetime
    updated_at: datetime
    submitted_at: datetime | None
    actions: list[str]


class EventOut(Schema):
    kind: str
    code: str
    params: dict[str, Any]
    actor: str | None
    note: str
    created_at: datetime


class DocumentDetail(DocumentItem):
    data: dict[str, Any]
    template: TemplateInDocumentOut
    review: ReviewSummaryOut | None
    created_by: PersonOut | None
    events: list[EventOut]


class DocumentPage(Schema):
    items: list[DocumentItem]
    count: int
    page: int
    pages: int


class DashboardOut(Schema):
    today: date
    my_drafts: int
    my_changes: int
    in_review: int
    approved_this_month: int
    amount_this_month: str


class WarningOut(Schema):
    code: str
    where: str
    message: str


class TemplateItem(Schema):
    id: int
    category: CategoryRefOut
    code: str
    name: str
    revision: int
    kind: str
    status: str
    amount_field: str
    field_count: int
    warnings: list[WarningOut]
    created_by: PersonOut | None
    created_at: datetime
    activated_at: datetime | None


class TemplateDetail(TemplateItem):
    fields: list[FieldOut]


class TemplateGroupOut(Schema):
    category: CategoryRefOut
    templates: list[TemplateItem]


class GroupRefOut(Schema):
    id: int
    name: str


class RouteRefOut(Schema):
    id: int
    name: str


class CategoryOut(CategoryRefOut):
    is_active: bool
    order: int
    needs_review: bool
    review_route_name: str
    review_route: RouteRefOut | None  # the next three: managers only
    groups: list[GroupRefOut]
    has_documents: bool
