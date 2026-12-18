"""Input / output shapes of the review API (see reviews/api.py)."""

from datetime import date, datetime
from typing import Any

from ninja import Schema
from pydantic import field_validator


def _blank_to_none(value):
    return None if isinstance(value, str) and not value.strip() else value


# --- Input ---------------------------------------------------------------------------------------


class RequestCreateIn(Schema):
    """Multipart form fields of POST /requests (files come as "files").
    `steps` is a JSON string: [{"name", "rule", "reviewer_ids": [...], "group_id": null}]."""

    title: str = ""
    description: str = ""
    due_date: date | None = None
    route_id: int | None = None
    steps: str | None = None

    @field_validator("due_date", "route_id", "steps", mode="before")
    @classmethod
    def _blank(cls, v):
        return _blank_to_none(v)


class DecideIn(Schema):
    decision: str  # approve | changes | reject
    comment: str = ""
    version: int
    on_behalf_of: int | None = None


class ResubmitIn(Schema):
    """Multipart form fields of POST /requests/{number}/resubmit (files = "files")."""

    note: str = ""
    version: int


class CancelIn(Schema):
    note: str = ""


class CommentIn(Schema):
    """Multipart form fields of POST /requests/{number}/comments (files = "files")."""

    text: str = ""


class ReplaceIn(Schema):
    user_id: int


class RouteStepIn(Schema):
    name: str = ""
    rule: str = "all"
    reviewer_ids: list[int] = []
    group_id: int | None = None


class RouteIn(Schema):
    name: str = ""
    description: str = ""
    is_active: bool = True
    steps: list[RouteStepIn] = []


class RoutePatchIn(Schema):
    name: str | None = None
    description: str | None = None
    is_active: bool | None = None
    steps: list[RouteStepIn] | None = None  # the whole chain, replaces the old one


class DelegationIn(Schema):
    delegate_id: int
    start_date: date
    end_date: date
    note: str = ""
    user_id: int | None = None  # MANAGE only: set it up for somebody else


# --- Output ----------------------------------------------------------------------------------------


class PersonOut(Schema):
    id: int
    name: str


class PersonChoiceOut(Schema):
    id: int
    name: str
    username: str


class GroupOut(Schema):
    id: int
    name: str
    member_count: int
    reviewer_count: int


class FileOut(Schema):
    id: int
    name: str
    size: int
    kind: str
    is_image: bool
    url: str
    uploaded_by: str | None
    created_at: datetime


class RouteRefOut(Schema):
    id: int
    name: str


class StepRefOut(Schema):
    order: int
    name: str


class RequestItem(Schema):
    number: str
    title: str
    status: str
    submitter: PersonOut
    route: RouteRefOut | None
    current_step: StepRefOut | None
    waiting_on: list[str]
    waiting_since: datetime | None
    due_date: date | None
    is_overdue: bool
    version: int
    created_at: datetime
    updated_at: datetime
    my_turn: bool
    actions: list[str]


class AssignmentOut(Schema):
    id: int
    reviewer: PersonOut
    decision: str
    decided_by: PersonOut | None
    decided_at: datetime | None
    version_seen: int | None
    comment: str


class StepOut(Schema):
    order: int
    name: str
    rule: str
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    assignments: list[AssignmentOut]


class VersionOut(Schema):
    version: int
    note: str
    created_at: datetime
    files: list[FileOut]


class EventOut(Schema):
    id: int
    kind: str
    code: str
    params: dict[str, Any]
    actor: str | None
    note: str
    version: int
    created_at: datetime


class SourceOut(Schema):
    module: str
    label: str
    url: str


class TurnOptionOut(Schema):
    assignment_id: int
    on_behalf_of: PersonOut | None


class RequestDetail(RequestItem):
    description: str
    finished_at: datetime | None
    source: SourceOut | None
    steps: list[StepOut]
    versions: list[VersionOut]
    comment_files: list[FileOut]
    events: list[EventOut]
    turn_options: list[TurnOptionOut]


class RequestPage(Schema):
    items: list[RequestItem]
    count: int
    page: int
    pages: int


class DashboardOut(Schema):
    to_me: int
    mine_active: int
    mine_changes: int
    overdue: int
    approved_this_month: int
    stuck: list[RequestItem]


class RouteStepOut(Schema):
    order: int
    name: str
    rule: str
    reviewers: list[PersonOut]
    group: RouteRefOut | None


class RouteOut(Schema):
    id: int
    name: str
    description: str
    is_active: bool
    steps: list[RouteStepOut]
    actions: list[str]


class DelegationOut(Schema):
    id: int
    user: PersonOut
    delegate: PersonOut
    start_date: date
    end_date: date
    note: str
    created_by: PersonOut | None
    created_at: datetime
    cancelled_at: datetime | None
    status: str  # active | upcoming | ended | cancelled
    is_effective: bool
    actions: list[str]
