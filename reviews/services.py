"""
The review workflow lives here, in one place, so the API stays thin and the
rules can be tested without HTTP. See docs/REVIEWS.md for the full spec.

    ส่งเรื่อง ─▶ ขั้น 1 ─ผ่าน─▶ ขั้น 2 ─ผ่าน─▶ ... ─▶ อนุมัติแล้ว
                  │  ▲
        ให้แก้ไข   ▼  │ ส่งเวอร์ชันใหม่ (เดินต่อจากขั้นที่ส่งกลับ)
                 changes          ไม่อนุมัติ = จบทันที · ยกเลิก = จบทันที

Errors (English message, code, params["field"]):
  ValidationError (HTTP 400, top-level `code` = the code below)
    required, too_long                       field title / name / steps / note
    invalid_choice                           field decision / box / status / rule (in steps)
    route_or_steps_required                  field route     neither or both of route / steps given
    route_inactive                           field route
    invalid_steps                            field steps     steps is not a list of objects
    too_many_steps                           field steps     more than 10
    step_no_reviewers                        field steps     a step without people or group
    reviewer_not_allowed                     field steps / user_id / delegate_id
                                             (no review access, inactive, unknown, or the submitter)
    group_not_found                          field steps
    cannot_review_own                        field steps     custom steps that list the submitter
    no_reviewers                             field steps     every step ended up empty
    name_taken                               field name      route name already used
    comment_required                         field comment   changes / reject without a reason
    choose_on_behalf                         field on_behalf_of   delegate for several people
    decide_own_first                         field on_behalf_of   you also have your own turn in this step
    already_decided                          field decision  this person already voted in the step
    resubmit_empty                           field note      resubmit with neither note nor file
    comment_empty                            field text
    reviewer_in_step                         field user_id   replace_reviewer: already in the step
    delegate_self / invalid_range / range_too_long / in_past / delegation_overlap
                                             field delegate_id / end_date / start_date
    user_not_found                           field delegate_id / user_id
    invalid_file_type / file_too_large       field files (from core.services.validate_upload)
  PermissionDenied (403)  this user could never do it on this request
  Conflict "status_changed" (409)  the user's role is fine but the request moved on

Timeline events (ReviewEvent kind / code, params):
  flow      submitted       {"route": <name or "">, "steps": n}
  flow      step_started    {"step": <name>, "order": n}
  flow      step_skipped    {"step", "order"}
  flow      step_passed     {"step", "order"}
  flow      finished        {"outcome": "approved"}
  flow      resubmitted     {}                     (note = what changed)
  flow      cancelled       {}                     (note = reason)
  decision  approved|changes|rejected   {"step", "order", "on_behalf_of"?: <owner name>}
  comment   comment         {"files": n, "file_ids": [...]}
  admin     reassigned      {"step", "order", "from", "to"}

Notifications (core.Notification.code; params always include `number`, `title`
and `actor` unless noted):
  review.your_turn            reviewers of the step that just started   (+ step)
  review.your_turn_delegate   their effective delegates                 (+ step, on_behalf_of)
  review.step_passed          submitter   (+ step, next_step)
  review.approved / review.rejected      submitter
  review.changes              submitter   (+ note)
  review.resubmitted          reviewers of the current step + delegates (+ step, note)
  review.cancelled            pending reviewers of the current step     (+ note)
  review.comment              submitter + reviewers of the current step
  review.reminder             reviewers + delegates                     (+ days, step)
  review.delegated            the delegate     params user, start, end   (no number/title)
  review.delegation_cancelled the delegate     params user               (no number/title)
"""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.template.defaultfilters import truncatechars
from django.utils import timezone

from core.errors import Conflict
from core.models import Level
from core.permissions import get_level, user_ids_with_level
from core.services import audit, next_document_number, notify, save_attachments
from core.templatetags.workhub import display_name

from .models import (
    MODULE,
    ReviewAssignment,
    ReviewDelegate,
    ReviewEvent,
    ReviewRequest,
    ReviewRoute,
    ReviewStep,
    RouteStep,
    StepRule,
)
from .signals import changes_requested, review_finished

S = ReviewRequest.Status
SS = ReviewStep.Status
D = ReviewAssignment.Decision
K = ReviewEvent.Kind

DECISIONS = {"approve": D.APPROVED, "changes": D.CHANGES, "reject": D.REJECTED}
MAX_STEPS = 10
MAX_DELEGATION_DAYS = 90
ACTION_KEYS = ("decide", "resubmit", "cancel", "comment", "replace")


# --- Small helpers -----------------------------------------------------------------


def _invalid(message, code, field):
    return ValidationError(message, code=code, params={"field": field})


def _label(review: ReviewRequest) -> str:
    return f"{review.number} {truncatechars(review.title, 40)}"


def _np(review: ReviewRequest, **extra) -> dict:
    """Standard notification params."""
    return {"number": review.number, "title": review.title, **extra}


def _event(review, user, kind, code, params=None, note="", version=None):
    return ReviewEvent.objects.create(
        request=review,
        actor=user,
        kind=kind,
        code=code,
        params=params or {},
        note=note,
        version=version or review.version,
    )


def _lock(review: ReviewRequest) -> ReviewRequest:
    """Re-read the request with a row lock so two people clicking at once
    cannot both win (SQLite has one writer anyway)."""
    return ReviewRequest.objects.select_for_update().get(pk=review.pk)


def _steps(review: ReviewRequest) -> list[ReviewStep]:
    """Steps in order (uses the prefetch cache when the caller made one)."""
    return sorted(review.steps.all(), key=lambda s: s.order)


def _active_step(review: ReviewRequest) -> ReviewStep | None:
    return next((s for s in _steps(review) if s.status == SS.ACTIVE), None)


def eligible_reviewer_ids() -> set[int]:
    """Active users with review access of at least VIEW."""
    return user_ids_with_level(MODULE, Level.VIEW)


def is_eligible_reviewer(user) -> bool:
    return bool(user and user.is_active and get_level(user, MODULE) >= Level.VIEW)


def resolve_user(user_id, field: str):
    """Active user for an id coming from the UI, else ValidationError user_not_found."""
    user = get_user_model().objects.filter(pk=user_id, is_active=True).first() if user_id else None
    if user is None:
        raise _invalid("Unknown user", "user_not_found", field)
    return user


# --- Delegation lookups ---------------------------------------------------------------


def delegations_on(on=None):
    on = on or timezone.localdate()
    return ReviewDelegate.objects.filter(cancelled_at__isnull=True, start_date__lte=on, end_date__gte=on)


def owner_ids(user, on=None) -> set[int]:
    """People `user` may decide for today (direct delegations only: a delegate
    of a delegate gets nothing)."""
    return set(delegations_on(on).filter(delegate=user).values_list("user_id", flat=True))


def _delegations_for(reviewer_ids, on=None):
    return delegations_on(on).filter(user_id__in=list(reviewer_ids)).select_related("user", "delegate")


# --- Who can see / do what ---------------------------------------------------------------


def can_view(user, review: ReviewRequest) -> bool:
    """Involved (submitter, assigned reviewer, effective delegate of a reviewer) or MANAGE."""
    level = get_level(user, MODULE)
    if level < Level.VIEW:
        return False
    if level >= Level.MANAGE or review.submitter_id == user.pk:
        return True
    ids = {user.pk} | owner_ids(user)
    return ReviewAssignment.objects.filter(step__request=review, reviewer_id__in=ids).exists()


def visible_review_ids(user, reviews) -> set[int]:
    """The pks among `reviews` that `can_view` would allow, in a constant number of queries
    (for lists: `can_view` costs queries per review)."""
    level = get_level(user, MODULE)
    if level < Level.VIEW:
        return set()
    if level >= Level.MANAGE:
        return {r.pk for r in reviews}
    mine = {r.pk for r in reviews if r.submitter_id == user.pk}
    rest = [r.pk for r in reviews if r.pk not in mine]
    if rest:
        ids = {user.pk} | owner_ids(user)
        mine |= set(
            ReviewAssignment.objects.filter(step__request_id__in=rest, reviewer_id__in=ids).values_list(
                "step__request_id", flat=True
            )
        )
    return mine


def _turn_pairs(user, review: ReviewRequest, owners: set[int] | None = None):
    """[(assignment, owner_or_None)]: every decision `user` could make right now."""
    if review.status != S.IN_REVIEW or review.submitter_id == user.pk:
        return []
    if get_level(user, MODULE) < Level.VIEW:
        return []
    step = _active_step(review)
    if step is None:
        return []
    assignments = list(step.assignments.all())
    if any(a.decided_by_id == user.pk for a in assignments):
        return []  # one person, one vote per step
    owners = owner_ids(user) if owners is None else owners
    pending = [a for a in assignments if a.decision == D.PENDING]
    own = [a for a in pending if a.reviewer_id == user.pk]
    if own:
        # Own slot first: deciding for someone else would use up the one vote and
        # leave this slot undecidable (deadlock in an "all" step).
        return [(own[0], None)]
    return [(a, a.reviewer) for a in pending if a.reviewer_id in owners]


def turn_options(user, review: ReviewRequest, owners: set[int] | None = None) -> list[dict]:
    """[{"assignment_id", "on_behalf_of": None | {"id", "name"}}] for the active step."""
    return [
        {
            "assignment_id": a.pk,
            "on_behalf_of": None if owner is None else {"id": owner.pk, "name": display_name(owner)},
        }
        for a, owner in _turn_pairs(user, review, owners)
    ]


def action_keys(user, review: ReviewRequest, owners: set[int] | None = None) -> list[str]:
    """What this user may do with the request right now (for the UI buttons)."""
    level = get_level(user, MODULE)
    if level < Level.VIEW:
        return []
    owners = owner_ids(user) if owners is None else owners
    is_submitter = review.submitter_id == user.pk
    manage = level >= Level.MANAGE
    if not (manage or is_submitter or _is_reviewer(user, review, owners)):
        return []
    keys = []
    if _turn_pairs(user, review, owners):
        keys.append("decide")
    if is_submitter and level >= Level.USE and review.status == S.CHANGES:
        keys.append("resubmit")
    if review.is_active and ((is_submitter and level >= Level.USE) or manage):
        keys.append("cancel")
    keys.append("comment")
    if manage and review.is_active and any(
        a.decision == D.PENDING and s.status in (SS.ACTIVE, SS.WAITING)
        for s in _steps(review)
        for a in s.assignments.all()
    ):
        keys.append("replace")
    return keys


def _is_reviewer(user, review, owners) -> bool:
    ids = {user.pk} | set(owners)
    return any(a.reviewer_id in ids for s in review.steps.all() for a in s.assignments.all())


# --- Notifications -----------------------------------------------------------------------


def _notify_reviewers(review, step, actor, code, message, *, delegate_code=None, only_pending=True, **extra):
    """Tell the people of `step` (and their effective delegates)."""
    assignments = list(step.assignments.select_related("reviewer"))
    if only_pending:
        assignments = [a for a in assignments if a.decision == D.PENDING]
    if not assignments:
        return
    url = review.get_absolute_url()
    params = _np(review, step=step.name, actor=display_name(actor) if actor else "", **extra)
    notify([a.reviewer for a in assignments], message, url, MODULE, actor=actor, code=code, params=params)
    for d in _delegations_for([a.reviewer_id for a in assignments]):
        if d.delegate_id == review.submitter_id:
            continue
        notify(
            [d.delegate],
            f"{message} (ในนามของ {display_name(d.user)})",
            url,
            MODULE,
            actor=actor,
            code=delegate_code or code,
            params={**params, "on_behalf_of": display_name(d.user)},
        )


def _send_finished(review: ReviewRequest, outcome: str) -> None:
    """review_finished goes out after the commit. send_robust: a broken
    receiver is logged by Django but must not turn a saved decision into an
    error page."""
    transaction.on_commit(lambda: review_finished.send_robust(sender=ReviewRequest, request=review, outcome=outcome))


def _send_changes(review: ReviewRequest, by, comment: str) -> None:
    transaction.on_commit(
        lambda: changes_requested.send_robust(sender=ReviewRequest, request=review, by=by, comment=comment)
    )


# --- Steps ---------------------------------------------------------------------------------


def _start_step(review: ReviewRequest, step: ReviewStep, actor) -> None:
    step.status = SS.ACTIVE
    step.started_at = timezone.now()
    step.save(update_fields=["status", "started_at"])
    review.current_step = step.order
    review.save()
    _event(review, actor, K.FLOW, "step_started", {"step": step.name, "order": step.order})
    _notify_reviewers(
        review,
        step,
        actor,
        "review.your_turn",
        f"ถึงคิวคุณรีวิว {_label(review)}",
        delegate_code="review.your_turn_delegate",
    )


def _finish_approved(review: ReviewRequest, actor) -> None:
    review.status = S.APPROVED
    review.finished_at = timezone.now()
    review.save()
    _event(review, actor, K.FLOW, "finished", {"outcome": "approved"})
    notify(
        [review.submitter],
        f"{_label(review)} อนุมัติครบทุกขั้นแล้ว",
        review.get_absolute_url(),
        MODULE,
        actor=actor,
        code="review.approved",
        params=_np(review, actor=display_name(actor)),
    )
    _send_finished(review, "approved")


def _advance_if_step_done(review: ReviewRequest, step: ReviewStep, actor) -> None:
    """After an approval: close the step when its rule is met, then start the next one."""
    if step.rule == StepRule.ANY:
        step.assignments.filter(decision=D.PENDING).update(decision=D.NOT_NEEDED)
    elif step.assignments.filter(decision=D.PENDING).exists():
        return  # "all": somebody still has to approve
    step.status = SS.DONE
    step.finished_at = timezone.now()
    step.save(update_fields=["status", "finished_at"])
    _event(review, actor, K.FLOW, "step_passed", {"step": step.name, "order": step.order})
    nxt = review.steps.filter(status=SS.WAITING).order_by("order").first()
    if nxt is None:
        _finish_approved(review, actor)
        return
    notify(
        [review.submitter],
        f"{_label(review)} ผ่านขั้น {step.name} แล้ว",
        review.get_absolute_url(),
        MODULE,
        actor=actor,
        code="review.step_passed",
        params=_np(review, step=step.name, next_step=nxt.name, actor=display_name(actor)),
    )
    _start_step(review, nxt, actor)


# --- Submit ---------------------------------------------------------------------------------


def _clean_title(title) -> str:
    title = (title or "").strip()
    if not title:
        raise _invalid("Title is required", "required", "title")
    if len(title) > ReviewRequest._meta.get_field("title").max_length:
        raise _invalid("Title is too long", "too_long", "title")
    return title


def _clean_steps(steps) -> list[dict]:
    """Validate steps coming from the UI: [{"name", "rule", "reviewer_ids", "group_id"}].
    Returns [{"name", "rule", "users": [User], "group": Group | None}]."""
    if not isinstance(steps, (list, tuple)):
        raise _invalid("steps must be a list", "invalid_steps", "steps")
    if not steps:
        raise _invalid("At least one step is required", "required", "steps")
    if len(steps) > MAX_STEPS:
        raise _invalid(f"At most {MAX_STEPS} steps", "too_many_steps", "steps")
    User = get_user_model()
    allowed = eligible_reviewer_ids()
    name_max = RouteStep._meta.get_field("name").max_length
    out = []
    for i, raw in enumerate(steps, start=1):
        if not isinstance(raw, dict):
            raise _invalid("Each step must be an object", "invalid_steps", "steps")
        name = str(raw.get("name") or "").strip()
        if not name:
            raise _invalid(f"Step {i} needs a name", "required", "steps")
        if len(name) > name_max:
            raise _invalid(f"Step {i} name is too long", "too_long", "steps")
        rule = raw.get("rule") or StepRule.ALL
        if rule not in StepRule.values:
            raise _invalid(f"Step {i}: rule must be all or any", "invalid_choice", "steps")
        ids = raw.get("reviewer_ids") or []
        if not isinstance(ids, (list, tuple)) or not all(isinstance(x, int) and not isinstance(x, bool) for x in ids):
            raise _invalid("reviewer_ids must be a list of ids", "invalid_steps", "steps")
        users = list(User.objects.filter(pk__in=set(ids), is_active=True).order_by("pk"))
        if len(users) != len(set(ids)) or any(u.pk not in allowed for u in users):
            raise _invalid(f"Step {i}: a reviewer has no review access", "reviewer_not_allowed", "steps")
        group = None
        group_id = raw.get("group_id")
        if group_id:
            group = Group.objects.filter(pk=group_id).first()
            if group is None:
                raise _invalid(f"Step {i}: unknown group", "group_not_found", "steps")
        if not users and group is None:
            raise _invalid(f"Step {i} needs a reviewer or a group", "step_no_reviewers", "steps")
        out.append({"name": name, "rule": rule, "users": users, "group": group})
    return out


def _step_people(users, group, submitter, allowed: set[int]) -> list:
    """Reviewers + group members, minus inactive / no review access / the submitter."""
    people = {u.pk: u for u in users}
    if group is not None:
        for u in group.user_set.filter(is_active=True).order_by("pk"):
            people.setdefault(u.pk, u)
    return [u for pk, u in sorted(people.items()) if pk in allowed and pk != submitter.pk and u.is_active]


def _plan_from_route(route: ReviewRoute, submitter, allowed) -> list[dict]:
    plan = []
    for rs in route.steps.select_related("reviewer_group").prefetch_related("reviewers").order_by("order"):
        plan.append(
            {
                "name": rs.name,
                "rule": rs.rule,
                "people": _step_people(rs.reviewers.all(), rs.reviewer_group, submitter, allowed),
            }
        )
    return plan


@transaction.atomic
def submit(
    user,
    *,
    title,
    description="",
    due_date=None,
    route: ReviewRoute | None = None,
    steps=None,
    files=(),
    source=None,
    source_module="",
    http_request=None,
) -> ReviewRequest:
    """Create a request from a route (copied now) or from custom `steps`."""
    if get_level(user, MODULE) < Level.USE:
        raise PermissionDenied("forbidden")
    title = _clean_title(title)
    if (route is None) == (steps is None):
        raise _invalid("Choose either a route or define the steps", "route_or_steps_required", "route")
    if due_date is not None and due_date < timezone.localdate():
        raise _invalid("The due date is in the past", "in_past", "due_date")
    allowed = eligible_reviewer_ids()
    if route is not None:
        if not route.is_active:
            raise _invalid("This route is not in use", "route_inactive", "route")
        plan = _plan_from_route(route, user, allowed)
    else:
        cleaned = _clean_steps(steps)
        if any(user in c["users"] for c in cleaned):
            raise _invalid("You cannot review your own request", "cannot_review_own", "steps")
        plan = [
            {"name": c["name"], "rule": c["rule"], "people": _step_people(c["users"], c["group"], user, allowed)}
            for c in cleaned
        ]
    if not any(p["people"] for p in plan):
        raise _invalid("Nobody is left to review this request", "no_reviewers", "steps")

    review = ReviewRequest(
        number=next_document_number("RV"),
        title=title,
        description=(description or "").strip(),
        route=route,
        submitter=user,
        due_date=due_date,
        source_module=(source_module or "")[:40],
    )
    if source is not None:
        review.source_type = ContentType.objects.get_for_model(source)
        review.source_id = source.pk
    review.save()
    _event(
        review, user, K.FLOW, "submitted", {"route": route.name if route else "", "steps": len(plan)}, version=1
    )
    now = timezone.now()
    created = []
    for order, p in enumerate(plan, start=1):
        step = ReviewStep.objects.create(
            request=review,
            order=order,
            name=p["name"],
            rule=p["rule"],
            status=SS.WAITING if p["people"] else SS.SKIPPED,
            finished_at=None if p["people"] else now,
        )
        ReviewAssignment.objects.bulk_create([ReviewAssignment(step=step, reviewer=u) for u in p["people"]])
        created.append(step)
    if files:
        save_attachments(review, files, MODULE, user, kind="v1")
    for step in created:
        if step.status == SS.SKIPPED:
            _event(review, user, K.FLOW, "step_skipped", {"step": step.name, "order": step.order})
    _start_step(review, next(s for s in created if s.status == SS.WAITING), user)
    audit(user, MODULE, "review_submit", f"ส่งรีวิว {_label(review)}", review, http_request)
    return review


# --- Decide ------------------------------------------------------------------------------------


@transaction.atomic
def decide(user, review: ReviewRequest, *, decision, comment="", version, on_behalf_of=None, http_request=None):
    """approve / changes / reject for the active step, as yourself or for someone
    you stand in for today. See docs/REVIEWS.md §3."""
    review = _lock(review)
    if get_level(user, MODULE) < Level.VIEW or review.submitter_id == user.pk:
        raise PermissionDenied("forbidden")
    owners = owner_ids(user)
    mine = ReviewAssignment.objects.filter(step__request=review, reviewer_id__in={user.pk} | owners)
    if not mine.exists():
        raise PermissionDenied("forbidden")  # not involved at all
    if review.status != S.IN_REVIEW or version != review.version:
        raise Conflict("status_changed", "The request has changed, reload and try again")

    if decision not in DECISIONS:
        raise _invalid("decision must be approve, changes or reject", "invalid_choice", "decision")
    comment = (comment or "").strip()
    if decision != "approve" and not comment:
        raise _invalid("Write the reason", "comment_required", "comment")

    step = review.steps.get(status=SS.ACTIVE)
    assignments = list(step.assignments.select_related("reviewer"))
    own = next((a for a in assignments if a.reviewer_id == user.pk and a.decision == D.PENDING), None)
    delegable = [a for a in assignments if a.decision == D.PENDING and a.reviewer_id in owners]

    target = None
    if on_behalf_of and on_behalf_of != user.pk:
        if on_behalf_of not in owners:
            raise PermissionDenied("forbidden")
        if own is not None:
            raise _invalid("Decide your own turn first", "decide_own_first", "on_behalf_of")
        target = next((a for a in delegable if a.reviewer_id == on_behalf_of), None)
    elif own is not None:
        target = own
    elif on_behalf_of == user.pk:
        target = None
    elif len(delegable) == 1:
        target = delegable[0]
    elif len(delegable) > 1:
        raise _invalid("Choose whom you are deciding for", "choose_on_behalf", "on_behalf_of")

    if target is None:
        # Never part of this step or an earlier one -> not yours to decide;
        # otherwise you already decided / the step moved on.
        was_involved = mine.filter(step__order__lte=step.order).exists()
        if was_involved:
            raise Conflict("status_changed", "Nothing is waiting for you any more, reload and try again")
        raise PermissionDenied("forbidden")
    if any(a.decided_by_id == user.pk for a in assignments):
        raise _invalid("You already decided in this step", "already_decided", "decision")

    now = timezone.now()
    outcome = DECISIONS[decision]
    target.decision = outcome
    target.decided_by = user
    target.decided_at = now
    target.version_seen = review.version
    target.comment = comment
    target.save()

    params = {"step": step.name, "order": step.order}
    if target.reviewer_id != user.pk:
        params["on_behalf_of"] = display_name(target.reviewer)
    event_code = {"approve": "approved", "changes": "changes", "reject": "rejected"}[decision]
    _event(review, user, K.DECISION, event_code, params, note=comment)
    actor_name = display_name(user)
    url = review.get_absolute_url()

    if decision == "approve":
        _advance_if_step_done(review, step, user)
    elif decision == "changes":
        review.status = S.CHANGES
        review.save()
        notify(
            [review.submitter],
            f"{_label(review)} ถูกส่งกลับให้แก้ไข: {truncatechars(comment, 80)}",
            url,
            MODULE,
            actor=user,
            code="review.changes",
            params=_np(review, step=step.name, actor=actor_name, note=truncatechars(comment, 80)),
        )
        _send_changes(review, user, comment)
    else:
        review.status = S.REJECTED
        review.finished_at = now
        review.save()
        step.finished_at = now  # the step it stopped at; its status stays as it was
        step.save(update_fields=["finished_at"])
        ReviewAssignment.objects.filter(step__request=review, decision=D.PENDING).update(decision=D.NOT_NEEDED)
        notify(
            [review.submitter],
            f"{_label(review)} ไม่ได้รับอนุมัติ: {truncatechars(comment, 80)}",
            url,
            MODULE,
            actor=user,
            code="review.rejected",
            params=_np(review, step=step.name, actor=actor_name, note=truncatechars(comment, 80)),
        )
        _send_finished(review, "rejected")

    audit(user, MODULE, f"review_{event_code}", f"{event_code} · {_label(review)} ขั้น {step.name}", review, http_request)
    return review


# --- Resubmit / cancel / comment -----------------------------------------------------------------


@transaction.atomic
def resubmit(user, review: ReviewRequest, *, note="", files=(), version, http_request=None) -> ReviewRequest:
    review = _lock(review)
    if get_level(user, MODULE) < Level.USE or review.submitter_id != user.pk:
        raise PermissionDenied("forbidden")
    if review.status != S.CHANGES or version != review.version:
        raise Conflict("status_changed", "The request has changed, reload and try again")
    note = (note or "").strip()
    files = list(files or [])
    if not note and not files:
        raise _invalid("Say what changed or attach the new file", "resubmit_empty", "note")

    review.version += 1
    review.status = S.IN_REVIEW
    review.save()
    if files:
        save_attachments(review, files, MODULE, user, kind=f"v{review.version}")
    # Continue from the step that sent it back: earlier steps keep their result,
    # everybody in this step decides again on the new version.
    step = review.steps.get(order=review.current_step)
    step.assignments.update(
        decision=D.PENDING, decided_by=None, decided_at=None, version_seen=None, comment="", last_reminded_at=None
    )
    step.started_at = timezone.now()
    step.save(update_fields=["started_at"])
    _event(review, user, K.FLOW, "resubmitted", {"step": step.name, "order": step.order}, note=note)
    _notify_reviewers(
        review,
        step,
        user,
        "review.resubmitted",
        f"{_label(review)} ส่งเวอร์ชัน {review.version} มาให้รีวิวอีกครั้ง",
        note=truncatechars(note, 80),
    )
    audit(user, MODULE, "review_resubmit", f"ส่งเวอร์ชัน {review.version} · {_label(review)}", review, http_request)
    return review


@transaction.atomic
def cancel(user, review: ReviewRequest, *, note="", http_request=None) -> ReviewRequest:
    review = _lock(review)
    level = get_level(user, MODULE)
    if not ((review.submitter_id == user.pk and level >= Level.USE) or level >= Level.MANAGE):
        raise PermissionDenied("forbidden")
    if not review.is_active:
        raise Conflict("status_changed", "The request has already finished")
    note = (note or "").strip()
    step = review.steps.filter(order=review.current_step).first()
    review.status = S.CANCELLED
    review.finished_at = timezone.now()
    review.save()
    if step is not None:
        step.finished_at = review.finished_at  # the step it stopped at; its status stays as it was
        step.save(update_fields=["finished_at"])
    _event(review, user, K.FLOW, "cancelled", note=note)
    if step is not None:
        _notify_reviewers(
            review,
            step,
            user,
            "review.cancelled",
            f"{_label(review)} ถูกยกเลิกแล้ว",
            note=truncatechars(note, 80),
        )
    ReviewAssignment.objects.filter(step__request=review, decision=D.PENDING).update(decision=D.NOT_NEEDED)
    audit(user, MODULE, "review_cancel", f"ยกเลิก {_label(review)}", review, http_request)
    _send_finished(review, "cancelled")
    return review


@transaction.atomic
def comment(user, review: ReviewRequest, *, text="", files=(), http_request=None) -> ReviewEvent:
    review = ReviewRequest.objects.get(pk=review.pk)
    if not can_view(user, review):
        raise PermissionDenied("forbidden")
    text = (text or "").strip()
    files = list(files or [])
    if not text and not files:
        raise _invalid("Write a message or attach a file", "comment_empty", "text")
    saved = save_attachments(review, files, MODULE, user, kind="comment") if files else []
    event = _event(
        review,
        user,
        K.COMMENT,
        "comment",
        {"files": len(saved), "file_ids": [a.pk for a in saved]},
        note=text,
    )
    step = review.steps.filter(order=review.current_step).first() if review.is_active else None
    recipients = [review.submitter]
    if step is not None:
        recipients += [a.reviewer for a in step.assignments.select_related("reviewer").filter(decision=D.PENDING)]
    notify(
        recipients,
        f"{display_name(user)} แสดงความคิดเห็นใน {_label(review)}",
        review.get_absolute_url(),
        MODULE,
        actor=user,
        code="review.comment",
        params=_np(review, actor=display_name(user), note=truncatechars(text, 80)),
    )
    audit(user, MODULE, "review_comment", f"ความคิดเห็นใน {_label(review)}", review, http_request)
    return event


# --- Replace a reviewer (MANAGE) ----------------------------------------------------------------


@transaction.atomic
def replace_reviewer(user, assignment: ReviewAssignment, new_user, http_request=None) -> ReviewRequest:
    if get_level(user, MODULE) < Level.MANAGE:
        raise PermissionDenied("forbidden")
    step_ref = ReviewStep.objects.get(pk=assignment.step_id)
    review = _lock(step_ref.request)
    assignment = ReviewAssignment.objects.select_related("step", "reviewer").get(pk=assignment.pk)
    step = assignment.step
    if not review.is_active or assignment.decision != D.PENDING or step.status not in (SS.ACTIVE, SS.WAITING):
        raise Conflict("status_changed", "This reviewer can no longer be replaced")
    if not is_eligible_reviewer(new_user) or new_user.pk == review.submitter_id:
        raise _invalid("This person cannot review this request", "reviewer_not_allowed", "user_id")
    if step.assignments.filter(reviewer=new_user).exists():
        raise _invalid("This person is already a reviewer in this step", "reviewer_in_step", "user_id")
    if step.assignments.filter(decided_by=new_user).exists():  # already used their one vote here: the new slot could never be decided
        raise _invalid("This person already decided in this step", "reviewer_in_step", "user_id")
    old = assignment.reviewer
    assignment.reviewer = new_user
    assignment.last_reminded_at = None
    assignment.save(update_fields=["reviewer", "last_reminded_at"])
    _event(
        review,
        user,
        K.ADMIN,
        "reassigned",
        {"step": step.name, "order": step.order, "from": display_name(old), "to": display_name(new_user)},
    )
    if step.status == SS.ACTIVE and review.status == S.IN_REVIEW:
        notify(
            [new_user],
            f"ถึงคิวคุณรีวิว {_label(review)}",
            review.get_absolute_url(),
            MODULE,
            actor=user,
            code="review.your_turn",
            params=_np(review, step=step.name, actor=display_name(user)),
        )
    audit(
        user,
        MODULE,
        "review_replace",
        f"เปลี่ยนผู้รีวิว {display_name(old)} → {display_name(new_user)} · {_label(review)}",
        review,
        http_request,
    )
    return review


# --- Routes (MANAGE) ------------------------------------------------------------------------------


def _require_manage(user):
    if get_level(user, MODULE) < Level.MANAGE:
        raise PermissionDenied("forbidden")


def _clean_route_name(name, route=None) -> str:
    name = (name or "").strip()
    if not name:
        raise _invalid("Name is required", "required", "name")
    if len(name) > ReviewRoute._meta.get_field("name").max_length:
        raise _invalid("Name is too long", "too_long", "name")
    clash = ReviewRoute.objects.filter(name__iexact=name)
    if route is not None:
        clash = clash.exclude(pk=route.pk)
    if clash.exists():
        raise _invalid("A route with this name already exists", "name_taken", "name")
    return name


def _save_route_steps(route: ReviewRoute, cleaned: list[dict]) -> None:
    route.steps.all().delete()
    for order, c in enumerate(cleaned, start=1):
        rs = RouteStep.objects.create(
            route=route, order=order, name=c["name"], rule=c["rule"], reviewer_group=c["group"]
        )
        rs.reviewers.set(c["users"])


@transaction.atomic
def create_route(user, data: dict, http_request=None) -> ReviewRoute:
    _require_manage(user)
    name = _clean_route_name(data.get("name"))
    cleaned = _clean_steps(data.get("steps"))
    route = ReviewRoute.objects.create(
        name=name, description=(data.get("description") or "").strip(), is_active=bool(data.get("is_active", True))
    )
    _save_route_steps(route, cleaned)
    audit(user, MODULE, "route_create", f"สร้างสายรีวิว {route.name}", route, http_request)
    return route


@transaction.atomic
def update_route(user, route: ReviewRoute, data: dict, http_request=None) -> ReviewRoute:
    """Only keys present in `data` change; `steps`, when present, replaces the whole chain."""
    _require_manage(user)
    route = ReviewRoute.objects.select_for_update().get(pk=route.pk)
    if "name" in data:
        route.name = _clean_route_name(data["name"], route)
    if "description" in data:
        route.description = (data["description"] or "").strip()
    if "is_active" in data:
        route.is_active = bool(data["is_active"])
    cleaned = _clean_steps(data["steps"]) if "steps" in data else None
    route.save()
    if cleaned is not None:
        _save_route_steps(route, cleaned)
    audit(user, MODULE, "route_update", f"แก้ไขสายรีวิว {route.name}", route, http_request)
    return route


# --- Delegations ------------------------------------------------------------------------------------


def delegation_action_keys(user, delegation: ReviewDelegate) -> list[str]:
    if delegation.cancelled_at is not None or delegation.end_date < timezone.localdate():
        return []
    level = get_level(user, MODULE)
    if level >= Level.MANAGE or (
        level >= Level.VIEW and user.pk in (delegation.user_id, delegation.created_by_id)
    ):
        return ["cancel"]
    return []


@transaction.atomic
def create_delegation(
    user, *, delegate, start_date, end_date, note="", for_user=None, http_request=None
) -> ReviewDelegate:
    level = get_level(user, MODULE)
    if level < Level.VIEW:
        raise PermissionDenied("forbidden")
    owner = for_user or user
    if owner.pk != user.pk and level < Level.MANAGE:
        raise PermissionDenied("forbidden")
    if delegate.pk == owner.pk:
        raise _invalid("You cannot stand in for yourself", "delegate_self", "delegate_id")
    if not is_eligible_reviewer(delegate):
        raise _invalid("This person has no access to reviews", "reviewer_not_allowed", "delegate_id")
    if end_date < start_date:
        raise _invalid("The end date is before the start date", "invalid_range", "end_date")
    if (end_date - start_date).days + 1 > MAX_DELEGATION_DAYS:
        raise _invalid(f"At most {MAX_DELEGATION_DAYS} days", "range_too_long", "end_date")
    if end_date < timezone.localdate():
        raise _invalid("The period is already over", "in_past", "end_date")
    note = (note or "").strip()
    if len(note) > ReviewDelegate._meta.get_field("note").max_length:
        raise _invalid("Note is too long", "too_long", "note")
    get_user_model().objects.select_for_update().get(pk=owner.pk)  # serialise per owner
    if ReviewDelegate.objects.filter(
        user=owner, cancelled_at__isnull=True, start_date__lte=end_date, end_date__gte=start_date
    ).exists():
        raise _invalid("This overlaps another delegation", "delegation_overlap", "start_date")
    delegation = ReviewDelegate.objects.create(
        user=owner, delegate=delegate, start_date=start_date, end_date=end_date, note=note, created_by=user
    )
    notify(
        [delegate],
        f"{display_name(owner)} ให้คุณรีวิวแทน {start_date} ถึง {end_date}",
        "/reviews/delegations.html",
        MODULE,
        actor=user,
        code="review.delegated",
        params={"user": display_name(owner), "start": start_date.isoformat(), "end": end_date.isoformat()},
    )
    audit(
        user,
        MODULE,
        "delegation_create",
        f"{display_name(delegate)} ทำแทน {display_name(owner)} {start_date}–{end_date}",
        delegation,
        http_request,
    )
    return delegation


@transaction.atomic
def cancel_delegation(user, delegation: ReviewDelegate, http_request=None) -> ReviewDelegate:
    delegation = ReviewDelegate.objects.select_for_update().get(pk=delegation.pk)
    level = get_level(user, MODULE)
    if level < Level.VIEW or not (level >= Level.MANAGE or user.pk in (delegation.user_id, delegation.created_by_id)):
        raise PermissionDenied("forbidden")
    if delegation.cancelled_at is not None:
        raise Conflict("status_changed", "Already cancelled")
    delegation.cancelled_at = timezone.now()
    delegation.save(update_fields=["cancelled_at"])
    notify(
        [delegation.delegate],
        f"{display_name(delegation.user)} ยกเลิกการให้คุณรีวิวแทน",
        "/reviews/delegations.html",
        MODULE,
        actor=user,
        code="review.delegation_cancelled",
        params={"user": display_name(delegation.user)},
    )
    audit(
        user,
        MODULE,
        "delegation_cancel",
        f"ยกเลิก {display_name(delegation.delegate)} ทำแทน {display_name(delegation.user)}",
        delegation,
        http_request,
    )
    return delegation


# --- Reminders (called by jobs.py) --------------------------------------------------------------------


def stuck_assignments(now=None):
    """Pending assignments of the active step that have waited >= REMIND_DAYS."""
    now = now or timezone.now()
    cutoff = now - timedelta(days=settings.WORKHUB_REVIEW_REMIND_DAYS)
    return ReviewAssignment.objects.filter(
        decision=D.PENDING,
        step__status=SS.ACTIVE,
        step__request__status=S.IN_REVIEW,
        step__started_at__lte=cutoff,
    )


def send_reminders(now=None) -> int:
    """Remind reviewers (and their delegates) who have held a request for
    WORKHUB_REVIEW_REMIND_DAYS days, then again at most every 24 h."""
    now = now or timezone.now()
    again = now - timedelta(hours=24)
    not_recent = Q(last_reminded_at__isnull=True) | Q(last_reminded_at__lte=again)
    sent = 0
    for a in stuck_assignments(now).filter(not_recent).select_related("step__request__submitter", "reviewer"):
        with transaction.atomic():
            # Claim it first so two scheduler runs cannot both send.
            claimed = (
                ReviewAssignment.objects.filter(pk=a.pk, decision=D.PENDING).filter(not_recent).update(last_reminded_at=now)
            )
            if not claimed:
                continue
            review, step = a.step.request, a.step
            days = max(0, (now - step.started_at).days)
            params = _np(review, step=step.name, days=days, actor="")
            url = review.get_absolute_url()
            message = f"{_label(review)} รอคุณรีวิวมา {days} วันแล้ว"
            notify([a.reviewer], message, url, MODULE, code="review.reminder", params=params)
            for d in _delegations_for([a.reviewer_id], timezone.localdate(now)):
                if d.delegate_id != review.submitter_id:
                    notify(
                        [d.delegate],
                        f"{message} (ในนามของ {display_name(d.user)})",
                        url,
                        MODULE,
                        code="review.reminder",
                        params={**params, "on_behalf_of": display_name(d.user)},
                    )
            sent += 1
    return sent


# --- Read helpers for selectors / work (no writes) ---------------------------------------------------


def ordered_steps(review: ReviewRequest) -> list[ReviewStep]:
    return _steps(review)


def has_turn(user, review: ReviewRequest, owners: set[int] | None = None) -> bool:
    return bool(_turn_pairs(user, review, owners))
