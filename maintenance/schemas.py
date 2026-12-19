"""Input / output shapes of the maintenance API (see maintenance/api.py)."""

from datetime import date, datetime
from typing import Any

from ninja import Field, Schema
from pydantic import field_validator


def _blank_to_none(value):
    return None if isinstance(value, str) and not value.strip() else value


# --- Input ------------------------------------------------------------------------------


class TicketCreateIn(Schema):
    """Multipart form fields of POST /tickets (files come as "files")."""

    title: str = ""
    description: str = ""
    machine: str = ""  # machine code, empty = none
    location: str = ""
    priority: int = 2
    due_date: date | None = None

    @field_validator("due_date", mode="before")
    @classmethod
    def _due(cls, v):
        return _blank_to_none(v)


class TicketPatchIn(Schema):
    """JSON of PATCH /tickets/{number}: send only what changes."""

    title: str | None = None
    description: str | None = None
    machine: str | None = None  # code, or null to clear
    location: str | None = None
    priority: int | None = None
    due_date: date | None = None  # null clears

    @field_validator("due_date", mode="before")
    @classmethod
    def _due(cls, v):
        return _blank_to_none(v)


class NoteIn(Schema):
    note: str = ""


class CompleteIn(Schema):
    """Multipart form fields of POST /tickets/{number}/complete (files = "files")."""

    cause: str = ""
    action_taken: str = ""
    parts_used: str = ""
    work_minutes: int | None = Field(None, ge=0, le=10080)  # up to one week
    note: str = ""

    @field_validator("work_minutes", mode="before")
    @classmethod
    def _minutes(cls, v):
        return _blank_to_none(v)


class AssignIn(Schema):
    assignee_id: int | None = None


class CommentIn(Schema):
    """Multipart form fields of POST /tickets/{number}/comments (files = "files")."""

    text: str = ""


class MachineIn(Schema):
    code: str = ""
    name: str = ""
    location: str = ""
    note: str = ""
    is_active: bool = True


class MachinePatchIn(Schema):
    code: str | None = None
    name: str | None = None
    location: str | None = None
    note: str | None = None
    is_active: bool | None = None


# --- Output -------------------------------------------------------------------------------


class PersonOut(Schema):
    id: int
    name: str


class PersonChoiceOut(Schema):
    id: int
    name: str
    is_technician: bool


class MachineRefOut(Schema):
    code: str
    name: str
    location: str


class ReportOut(Schema):
    cause: str
    action_taken: str
    parts_used: str
    work_minutes: int | None


class FileOut(Schema):
    id: int
    name: str
    size: int
    kind: str
    is_image: bool
    url: str
    uploaded_by: str | None
    created_at: datetime


class EventOut(Schema):
    id: int
    kind: str
    code: str
    params: dict[str, Any]
    actor: str | None
    from_status: str
    to_status: str
    note: str
    text: str
    created_at: datetime


class TicketItem(Schema):
    number: str
    title: str
    place: str
    machine_code: str | None
    status: str
    priority: int
    assignee: PersonOut | None
    reporter: PersonOut
    due_date: date | None
    created_at: datetime
    is_overdue: bool
    is_active: bool
    age_days: int
    reopen_count: int
    actions: list[str]


class TicketDetail(TicketItem):
    description: str
    location: str
    machine: MachineRefOut | None
    accepted_at: datetime | None
    started_at: datetime | None
    done_at: datetime | None
    closed_at: datetime | None
    report: ReportOut | None
    files: list[FileOut]
    events: list[EventOut]


class TicketPage(Schema):
    items: list[TicketItem]
    count: int
    page: int
    pages: int


class KpiOut(Schema):
    today: int
    open: int
    unassigned: int
    waiting_verify: int
    overdue: int
    closed_today: int
    oldest_days: int | None
    avg_repair_hours: float | None


class WorkloadOut(Schema):
    user_id: int
    name: str
    open: int


class TopMachineOut(Schema):
    code: str
    name: str
    count: int


class DashboardOut(Schema):
    kpi: KpiOut
    workload: list[WorkloadOut]
    top_machines: list[TopMachineOut]


class BoardColumns(Schema):
    new: list[TicketItem]
    working: list[TicketItem]
    done: list[TicketItem]


class BoardOut(Schema):
    kpi: KpiOut
    columns: BoardColumns
    generated_at: datetime


class MachineItem(Schema):
    code: str
    name: str
    location: str
    is_active: bool
    open_count: int


class MachinePage(Schema):
    items: list[MachineItem]
    count: int
    page: int
    pages: int


class MachineStatsOut(Schema):
    total: int
    last_90: int
    active: int
    minutes_year: int


class MachineDetail(Schema):
    code: str
    name: str
    location: str
    note: str
    is_active: bool
    report_url: str
    stats: MachineStatsOut
    actions: list[str]
