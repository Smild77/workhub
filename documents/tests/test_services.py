import io
from datetime import timedelta
from decimal import Decimal

import docx
import openpyxl
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.utils import timezone

from core.errors import AppError, Conflict
from core.models import AuditLog, Level, Profile
from documents import examples, receivers, services
from documents.models import Category, Document, FormTemplate
from reviews import services as review_services
from reviews.models import ReviewRequest

from .base import Base, upload
from .files import docx_bytes, docx_text, png_bytes, xlsx_bytes

S = Document.Status


def codes_of(exc: ValidationError):
    return sorted((e.params["field"], e.code) for e in exc.error_list)


def rendered_text(data: bytes) -> str:
    return docx_text(data)


class DraftTests(Base):
    def test_create_draft_numbers_and_normalises(self):
        doc = self.draft(title="  เบิกค่าอะไหล่  ", data={**self.VALUES, "amount_1": "1,200", "amount_2": 50.5, "receipt_attached": "true"})
        self.assertRegex(doc.number, r"^FN-\d{4}-0001$")
        self.assertEqual(doc.status, S.DRAFT)
        self.assertEqual((doc.title, doc.requester, doc.created_by, doc.category, doc.template), ("เบิกค่าอะไหล่", self.maker, self.maker, self.fn, self.tpl))
        self.assertEqual(doc.doc_date, timezone.localdate())
        self.assertEqual((doc.data["amount_1"], doc.data["amount_2"], doc.data["receipt_attached"]), ("1200.00", "50.50", True))
        self.assertEqual(doc.data["purpose"], "ซื้ออะไหล่\nเร่งด่วน")
        self.assertEqual(self.events(doc), ["created"])
        self.assertEqual(self.draft().number[-4:], "0002")

    def test_amount_is_decimal_never_float(self):
        doc = self.draft(data={"amount_1": "0.1", "amount_2": "0.2", "item_1": "x"})
        self.assertEqual(doc.template.amount_field, "total")
        self.assertEqual(self.fresh(doc).amount, Decimal("0.30"))
        self.assertIsInstance(self.fresh(doc).amount, Decimal)
        doc = self.draft(data={})
        self.assertEqual(self.fresh(doc).amount, Decimal("0.00"))

    def test_department_defaults_to_the_profile(self):
        profile = Profile.for_user(self.maker)
        profile.department = "ฝ่ายผลิต 1"
        profile.save()
        self.assertEqual(self.draft().department, "ฝ่ายผลิต 1")
        self.assertEqual(self.draft(department="คลัง").department, "คลัง")
        self.assertEqual(self.draft(department="").department, "")

    def test_validation_reports_every_problem(self):
        services.update_template(self.manager, self.tpl, {"name": "x"})  # active: name only
        draft_tpl = services.import_template(self.manager, category=self.fn, code="FN-01", name="ใบขอเบิกเงิน", file=upload("e.docx", examples.build_expense_docx()))
        services.update_template(
            self.manager, draft_tpl, {"fields": [{"name": "pay_to", "required": True}, {"name": "purpose", "required": True}]}
        )
        tpl = services.activate(self.manager, draft_tpl)
        with self.assertRaises(ValidationError) as ctx:
            services.create_draft(
                self.maker,
                tpl,
                title=" ",
                doc_date=timezone.localdate() + timedelta(days=1),
                data={"amount_1": "abc", "amount_2": "-1", "pay_method": "บิตคอยน์", "item_1": "x" * 201, "purpose": "y" * 2001, "receipt_attached": "maybe"},
            )
        self.assertEqual(
            codes_of(ctx.exception),
            sorted(
                [
                    ("title", "required"),
                    ("doc_date", "in_future"),
                    ("data.amount_1", "invalid_number"),
                    ("data.amount_2", "invalid_number"),
                    ("data.pay_method", "invalid_choice"),
                    ("data.item_1", "too_long"),
                    ("data.purpose", "too_long"),
                    ("data.receipt_attached", "invalid_value"),
                    ("data.pay_to", "required"),
                ]
            ),
        )
        self.assertFalse(Document.objects.filter(template=tpl).exists())

    def test_negative_total_is_a_field_error_and_a_render_value_error_is_render_failed(self):
        from unittest import mock

        tpl = self.import_active(self.gn, "GN-03", "ยอด", docx_bytes(["{{ n_1:number }} {{ n_2:number }} {{ total:sum(n) }}"]), "t.docx")
        with self.assertRaises(ValidationError) as ctx:
            services.create_draft(self.maker, tpl, title="x", data={"n_1": "5", "n_2": "-9"})
        self.assertEqual(codes_of(ctx.exception), [("data.total", "negative_total")])
        doc = services.create_draft(self.maker, tpl, title="x", data={"n_1": "5", "n_2": "-4"})
        self.assertEqual(doc.amount, Decimal("1.00"))
        with mock.patch("documents.services.render", side_effect=ValueError("boom")):
            with self.assertRaises(ValidationError) as ctx:
                services.render_file(self.maker, doc)
        self.assertEqual(codes_of(ctx.exception), [("template", "render_failed")])

    def test_total_too_large_for_the_amount_column(self):
        tpl = self.import_active(self.gn, "GN-04", "ยอดใหญ่", docx_bytes(["{{ m_1:money }} {{ m_2:money }} {{ m_3:money }} {{ total:sum(m) }}"]), "t.docx")
        big = "999999999999"
        with self.assertRaises(ValidationError) as ctx:
            services.create_draft(self.maker, tpl, title="x", data={"m_1": big, "m_2": big, "m_3": big})
        self.assertEqual(codes_of(ctx.exception), [("data.total", "too_large")])
        doc = services.create_draft(self.maker, tpl, title="x", data={"m_1": big})
        with self.assertRaises(ValidationError) as ctx:
            services.update_draft(self.maker, doc, updated_at=doc.updated_at, data={"m_2": "1"})
        self.assertEqual(codes_of(ctx.exception), [("data.total", "too_large")])

    def test_invalid_date_and_number_in_fields(self):
        tpl = self.import_active(self.gn, "GN-02", "ทดสอบ", docx_bytes(["{{ d:date }} {{ n:number }}"]), "t.docx")
        with self.assertRaises(ValidationError) as ctx:
            services.create_draft(self.maker, tpl, title="x", data={"d": "31/12/2026", "n": "1e999"})
        self.assertEqual(codes_of(ctx.exception), [("data.d", "invalid_date"), ("data.n", "invalid_number")])
        doc = services.create_draft(self.maker, tpl, title="x", data={"d": "2026-12-31", "n": "1,250.50"})
        self.assertEqual(doc.data, {"d": "2026-12-31", "n": "1250.5"})

    def test_title_too_long(self):
        with self.assertRaises(ValidationError) as ctx:
            self.draft(title="ก" * 201)
        self.assertEqual(codes_of(ctx.exception), [("title", "too_long")])

    def test_needs_use_level_and_an_active_template(self):
        for user in (self.viewer, self.nobody, self.reviewer_only):
            with self.assertRaises(PermissionDenied):
                self.draft(user)
        retired = services.retire(self.manager, self.tpl)
        with self.assertRaises(ValidationError) as ctx:
            self.draft(template=retired)
        self.assertEqual(codes_of(ctx.exception), [("template_id", "template_inactive")])
        services.update_category(self.manager, self.gn, {"is_active": False})
        with self.assertRaises(ValidationError):
            self.draft(template=self.memo)

    def test_update_draft_merges_and_recalculates(self):
        doc = self.draft()
        updated = services.update_draft(self.maker, doc, updated_at=doc.updated_at, title="ใหม่", data={"amount_2": "100", "item_3": "น็อต"})
        self.assertEqual((updated.title, updated.data["amount_1"], updated.data["amount_2"], updated.data["item_3"]), ("ใหม่", "1200.00", "100.00", "น็อต"))
        self.assertEqual(self.fresh(doc).amount, Decimal("1300.00"))
        self.assertEqual(self.events(doc), ["created", "edited"])

    def test_only_the_creator_edits_and_only_while_editable(self):
        doc = self.draft()
        for user in (self.maker2, self.manager, self.acc1):
            with self.assertRaises(PermissionDenied):
                services.update_draft(user, doc, updated_at=doc.updated_at, title="x")
        self.submit(doc)
        doc.refresh_from_db()
        with self.assertRaises(Conflict):
            services.update_draft(self.maker, doc, updated_at=doc.updated_at, title="x")

    def test_stale_page_gets_409(self):
        doc = self.draft()
        seen = doc.updated_at
        services.update_draft(self.maker, doc, updated_at=seen, title="สอง")
        with self.assertRaises(Conflict) as ctx:
            services.update_draft(self.maker, doc, updated_at=seen, title="สาม")
        self.assertEqual((ctx.exception.code, ctx.exception.status), ("status_changed", 409))
        with self.assertRaises(Conflict):
            services.submit(self.maker, doc, updated_at=seen)
        self.assertEqual(self.fresh(doc).title, "สอง")
        self.assertEqual(self.fresh(doc).status, S.DRAFT)

    def test_the_stamp_is_compared_to_the_millisecond(self):
        """JSON carries milliseconds only, so that is what a page can send back."""
        doc = self.draft()
        printed = doc.updated_at.replace(microsecond=doc.updated_at.microsecond // 1000 * 1000)
        services.update_draft(self.maker, doc, updated_at=printed, title="ได้")
        later = self.fresh(doc).updated_at + timedelta(milliseconds=2)
        with self.assertRaises(Conflict):
            services.update_draft(self.maker, doc, updated_at=later - timedelta(milliseconds=5), title="ไม่ได้")

    def test_delete_draft(self):
        doc = self.draft()
        with self.assertRaises(PermissionDenied):
            services.delete_draft(self.maker2, doc)
        services.delete_draft(self.maker, doc)
        self.assertFalse(Document.objects.filter(pk=doc.pk).exists())
        self.assertTrue(AuditLog.objects.filter(action="document_delete", object_repr__startswith=doc.number).exists())
        sent = self.submit()
        with self.assertRaises(Conflict):
            services.delete_draft(self.maker, sent)
        self.assertTrue(Document.objects.filter(pk=sent.pk).exists())


class SubmitAndReviewTests(Base):
    def test_full_story_with_changes_and_signatures_of_whoever_clicked(self):
        for user, color in ((self.sup, (200, 0, 0, 255)), (self.acc1, (0, 150, 0, 255)), (self.mgr, (0, 0, 0, 255))):
            self.signature(user, color)
        doc = self.draft()
        doc = self.submit(doc, note="ด่วนครับ")
        self.assertEqual((doc.status, doc.submitted_at is not None), (S.IN_REVIEW, True))
        review = self.review_of(doc)
        self.assertEqual((review.source_module, review.source, review.route, review.submitter), ("documents", doc, self.route, self.maker))
        self.assertEqual((review.title, review.description), (str(doc), "ด่วนครับ"))
        attachment = review.attachments.get()
        self.assertEqual((attachment.kind, attachment.original_name), ("v1", f"{doc.number}.docx"))
        with attachment.file.open("rb") as fh:
            v1 = fh.read()
        self.assertIn("ร้านวัสดุ", rendered_text(v1))
        self.assertEqual(len(docx.Document(io.BytesIO(v1)).inline_shapes), 1)  # only the requester has signed so far

        # step 1 asks for changes
        doc = self.decide(self.sup, doc, "changes", comment="ใบเสร็จไม่ชัด")
        self.assertEqual(doc.status, S.CHANGES)
        [note] = self.notifications_for(self.maker, "documents.changes")
        self.assertEqual((note.params["number"], note.params["note"], note.url), (doc.number, "ใบเสร็จไม่ชัด", doc.get_absolute_url()))
        self.assertEqual(self.events(doc), ["created", "submitted", "review_changes"])

        # edit and send again: same review request, version 2, a new file
        services.update_draft(self.maker, doc, updated_at=doc.updated_at, data={"amount_2": "99.50"})
        doc = self.submit(doc, note="แนบใหม่แล้ว")
        self.assertEqual(doc.status, S.IN_REVIEW)
        review = self.review_of(doc)
        self.assertEqual((review.version, review.status), (2, "in_review"))
        v2 = review.attachments.get(kind="v2")
        with v2.file.open("rb") as fh:
            self.assertIn("1,299.50", rendered_text(fh.read()))

        # approvals: step 2 is "any": acc1 clicks, acc2 is not needed; step 3 the manager, through a delegate
        self.decide(self.sup, doc)
        self.decide(self.acc1, doc)
        stand_in = self.user("stand_in", self.accounting)
        self.signature(stand_in, (120, 0, 120, 255))
        self.delegate(self.mgr, stand_in)
        doc = self.decide(stand_in, doc)
        self.assertEqual(doc.status, S.APPROVED)
        self.assertEqual(self.events(doc), ["created", "submitted", "review_changes", "edited", "resubmitted", "review_approved"])
        self.assertEqual(len(self.notifications_for(self.maker, "documents.approved")), 1)

        data, name, _ = services.render_file(self.maker, doc)
        self.assertEqual(name, f"{doc.number}.docx")
        text = rendered_text(data)
        self.assertIn("Sup", text)  # step 1
        self.assertIn("Acc1", text)  # step 2 (any): the person who clicked, not acc2
        self.assertNotIn("Acc2", text)
        self.assertIn("Stand_In", text)  # step 3: whoever really clicked, not the manager they stood in for
        self.assertNotIn("Mgr", text)
        self.assertEqual(len(docx.Document(io.BytesIO(data)).inline_shapes), 4)  # requester + three approvers

    def test_no_route_means_done(self):
        doc = self.draft(template=self.memo, title="แจ้งทราบ", data={"to_whom": "ทุกคน", "body": "ทดสอบ"})
        doc = self.submit(doc)
        self.assertEqual((doc.status, doc.review_id), (S.DONE, None))
        self.assertEqual(self.events(doc), ["created", "submitted", "done"])
        self.assertFalse(ReviewRequest.objects.exists())
        with self.assertRaises(Conflict):
            services.cancel(self.maker, doc)  # finished

    def test_only_the_creator_submits(self):
        doc = self.draft()
        for user in (self.maker2, self.manager, self.acc1):
            with self.assertRaises(PermissionDenied):
                services.submit(user, doc, updated_at=doc.updated_at)

    def test_submit_needs_review_access(self):
        from .base import access

        lonely = self.user("lonely", access("ผลิตไม่มีรีวิว", Level.USE, None))
        doc = self.draft(lonely)
        with self.assertRaises(PermissionDenied):  # the review module refuses; nothing is left half done
            services.submit(lonely, doc, updated_at=doc.updated_at)
        self.assertEqual((self.fresh(doc).status, self.fresh(doc).review_id), (S.DRAFT, None))
        self.assertFalse(ReviewRequest.objects.exists())

    def test_cancel_during_review_by_the_creator(self):
        doc = self.submit()
        review = self.review_of(doc)
        with self.captureOnCommitCallbacks(execute=True):
            doc = services.cancel(self.maker, doc, note="ส่งผิด")
        self.assertEqual(doc.status, S.CANCELLED)
        self.assertEqual(self.review_of(doc).status, ReviewRequest.Status.CANCELLED)
        self.assertEqual(self.events(doc), ["created", "submitted", "cancelled"])  # the review's signal found us done already
        self.assertEqual(self.notifications_for(self.maker, "documents.cancelled"), [])  # he did it himself
        self.assertEqual(review.pk, self.review_of(doc).pk)

    def test_cancel_by_a_manager_tells_the_requester(self):
        doc = self.submit()
        with self.captureOnCommitCallbacks(execute=True):
            services.cancel(self.manager, doc, note="ซ้ำ")
        self.assertEqual(self.fresh(doc).status, S.CANCELLED)
        [n] = self.notifications_for(self.maker, "documents.cancelled")
        self.assertEqual(n.params["note"], "ซ้ำ")

    def test_cancel_rules(self):
        doc = self.draft()
        with self.assertRaises(PermissionDenied):
            services.cancel(self.maker2, doc)
        doc = services.cancel(self.maker, doc)
        self.assertEqual(doc.status, S.CANCELLED)
        with self.assertRaises(Conflict):
            services.cancel(self.maker, doc)

    def test_cancel_in_the_review_module_cancels_the_document(self):
        doc = self.submit()
        with self.captureOnCommitCallbacks(execute=True):
            review_services.cancel(self.maker, self.review_of(doc), note="เปลี่ยนใจ")
        self.assertEqual(self.fresh(doc).status, S.CANCELLED)
        self.assertEqual(self.events(doc), ["created", "submitted", "review_cancelled"])

    def test_rejected(self):
        doc = self.submit()
        doc = self.decide(self.sup, doc, "reject", comment="งบหมด")
        self.assertEqual(doc.status, S.REJECTED)
        [n] = self.notifications_for(self.maker, "documents.rejected")
        self.assertEqual(n.params["note"], "งบหมด")
        with self.assertRaises(Conflict):
            services.cancel(self.maker, doc)

    def test_cancel_while_changes_were_asked(self):
        doc = self.decide(self.sup, self.submit(), "changes")
        self.assertEqual(doc.status, S.CHANGES)
        with self.captureOnCommitCallbacks(execute=True):
            doc = services.cancel(self.maker, doc)
        self.assertEqual((doc.status, self.review_of(doc).status), (S.CANCELLED, "cancelled"))

    def test_review_route_must_be_usable(self):
        review_services.update_route(self.manager, self.route, {"is_active": False})
        doc = self.draft()
        with self.assertRaises(ValidationError) as ctx:
            services.submit(self.maker, doc, updated_at=doc.updated_at)
        self.assertEqual(codes_of(ctx.exception), [("route", "route_inactive")])
        self.assertEqual(self.fresh(doc).status, S.DRAFT)  # nothing half done
        self.assertFalse(ReviewRequest.objects.exists())


class ReceiverTests(Base):
    def test_signals_twice_do_not_notify_twice(self):
        doc = self.submit()
        doc = self.decide(self.sup, doc, "changes")
        review = self.review_of(doc)
        receivers.handle_changes_requested(review, self.sup, "อีกที")
        receivers.handle_changes_requested(review, self.sup, "อีกที")
        self.assertEqual(len(self.notifications_for(self.maker, "documents.changes")), 1)
        self.assertEqual(self.events(doc).count("review_changes"), 1)

        services.update_draft(self.maker, doc, updated_at=doc.updated_at, title="แก้แล้ว")
        doc = self.submit(doc)
        doc = self.approve_all(doc)
        review = self.review_of(doc)
        for _ in range(2):
            receivers.handle_review_finished(review, "approved")
        self.assertEqual(len(self.notifications_for(self.maker, "documents.approved")), 1)
        self.assertEqual(self.events(doc).count("review_approved"), 1)
        receivers.handle_review_finished(review, "rejected")  # a late, contradicting signal changes nothing
        self.assertEqual(self.fresh(doc).status, S.APPROVED)

    def test_a_late_signal_does_not_undo_what_happened_since(self):
        doc = self.submit()
        doc = self.decide(self.sup, doc, "changes")
        review = self.review_of(doc)
        services.update_draft(self.maker, doc, updated_at=doc.updated_at, title="แก้แล้ว")
        doc = self.submit(doc)
        self.assertEqual(doc.status, S.IN_REVIEW)
        receivers.handle_changes_requested(review, self.sup, "สัญญาณเก่า")  # arrives after the resubmit
        self.assertEqual(self.fresh(doc).status, S.IN_REVIEW)
        receivers.handle_review_finished(review, "approved")  # nobody approved it
        receivers.handle_review_finished(review, "cancelled")
        self.assertEqual(self.fresh(doc).status, S.IN_REVIEW)
        self.assertEqual(len(self.notifications_for(self.maker, "documents.changes")), 1)

    def test_only_documents_reviews_are_handled(self):
        doc = self.submit()
        plain = review_services.submit(self.maker2, title="ธรรมดา", route=self.route)
        self.assertEqual(plain.source_module, "")
        with self.captureOnCommitCallbacks(execute=True):
            review_services.decide(self.sup, plain, decision="reject", comment="x", version=1)
        self.assertEqual(self.fresh(doc).status, S.IN_REVIEW)
        # a review that claims to come from documents but has no document is ignored too
        orphan = review_services.submit(self.maker2, title="ไม่มีเอกสาร", route=self.route, source_module="documents")
        receivers.handle_review_finished(orphan, "approved")

    def test_a_broken_receiver_does_not_break_the_decision(self):
        doc = self.submit()
        original = services.apply_review_result
        services.apply_review_result = lambda *a, **k: 1 / 0
        try:
            with self.assertLogs("django.dispatch", level="ERROR"):
                with self.captureOnCommitCallbacks(execute=True):
                    review_services.decide(self.sup, self.review_of(doc), decision="reject", comment="x", version=1)
        finally:
            services.apply_review_result = original
        self.assertEqual(self.review_of(doc).status, "rejected")
        self.assertEqual(self.fresh(doc).status, S.IN_REVIEW)  # stale, but the reviewer's click was saved


class VisibilityTests(Base):
    def setUp(self):
        super().setUp()
        self.doc = self.submit()

    def can(self, user):
        return services.can_view(user, Document.objects.select_related("category", "review").get(pk=self.doc.pk))

    def test_who_sees_what(self):
        self.assertTrue(self.can(self.maker))  # the requester
        self.assertTrue(self.can(self.manager))  # MANAGE
        self.assertTrue(self.can(self.acc2))  # in a group of the category
        self.assertTrue(self.can(self.sup))  # a reviewer, with VIEW in documents
        self.assertTrue(self.can(self.mgr))  # a reviewer of a later step
        for user in (self.maker2, self.other, self.viewer, self.nobody):
            self.assertFalse(self.can(user), user.username)
        self.assertFalse(self.can(self.reviewer_only))  # a reviewer without access to the module cannot open it here

    def test_category_group_sees_everything_of_the_category_only(self):
        gn_doc = self.draft(template=self.memo, title="อื่น", data={})
        self.assertTrue(services.can_view(self.acc1, self.fresh(self.doc)))
        self.assertFalse(services.can_view(self.acc1, Document.objects.select_related("category").get(pk=gn_doc.pk)))

    def test_view_level_user_sees_own_documents(self):
        extra = access_doc = self.draft()
        Document.objects.filter(pk=extra.pk).update(requester=self.viewer, created_by=self.viewer)
        self.assertTrue(services.can_view(self.viewer, Document.objects.select_related("category", "review").get(pk=extra.pk)))

    def test_actions(self):
        doc = Document.objects.select_related("category", "review").get(pk=self.doc.pk)
        self.assertEqual(services.action_keys(self.maker, doc), ["cancel", "download"])
        self.assertEqual(services.action_keys(self.manager, doc), ["cancel", "download"])
        self.assertEqual(services.action_keys(self.acc1, doc), ["download"])
        self.assertEqual(services.action_keys(self.other, doc), [])
        draft = self.draft()
        self.assertEqual(services.action_keys(self.maker, draft), ["edit", "submit", "cancel", "delete", "download"])
        self.assertEqual(services.action_keys(self.maker2, draft), [])
        changes = self.decide(self.sup, doc, "changes")
        changes = Document.objects.select_related("category", "review").get(pk=changes.pk)
        self.assertEqual(services.action_keys(self.maker, changes), ["edit", "submit", "cancel", "download"])


class DownloadTests(Base):
    def test_every_download_is_logged_and_audited(self):
        doc = self.draft()
        for _ in range(2):
            data, name, content_type = services.render_file(self.maker, doc)
        self.assertEqual(self.events(doc), ["created", "downloaded", "downloaded"])
        self.assertEqual(AuditLog.objects.filter(action="document_download", actor=self.maker).count(), 2)
        self.assertTrue(content_type.endswith("wordprocessingml.document"))
        self.assertIn("1,250.50", rendered_text(data))
        self.assertIn("หนึ่งพันสองร้อยห้าสิบบาทห้าสิบสตางค์", rendered_text(data))
        self.assertIn("FN-", rendered_text(data))

    def test_nothing_is_stored_for_downloads(self):
        from core.models import Attachment

        doc = self.draft()
        services.render_file(self.maker, doc)
        self.assertEqual(Attachment.objects.count(), 0)

    def test_only_people_who_can_see_it_download(self):
        doc = self.draft()
        for user in (self.maker2, self.other, self.nobody):
            with self.assertRaises(PermissionDenied):
                services.render_file(user, doc)
        with self.assertRaises(PermissionDenied):
            services.render_file(self.acc1, doc)  # category group: not somebody's draft...
        services.render_file(self.manager, doc)
        doc = self.submit(doc)
        services.render_file(self.acc1, doc)  # ...but once it is sent
        self.assertEqual(self.events(doc).count("downloaded"), 2)

    def test_an_unreadable_signature_leaves_the_place_blank(self):
        profile = Profile.for_user(self.maker)
        profile.signature.save("broken.png", ContentFile(b"this is not a picture"))
        doc = self.draft()
        Document.objects.filter(pk=doc.pk).update(submitted_at=timezone.now())  # the requester signs once it was sent
        doc = self.fresh(doc)
        with self.assertLogs("documents.services", level="WARNING"):
            data, _, _ = services.render_file(self.maker, doc)
        self.assertEqual(len(docx.Document(io.BytesIO(data)).inline_shapes), 0)
        profile.signature.delete(save=True)  # file gone altogether
        Profile.objects.filter(pk=profile.pk).update(signature="signatures/does-not-exist.png")
        with self.assertLogs("documents.services", level="WARNING"):
            data, _, _ = services.render_file(self.maker, doc)
        self.assertIn("ร้านวัสดุ", rendered_text(data))

    def test_signatures_only_where_they_mean_something(self):
        for user in (self.sup, self.acc1, self.mgr):
            self.signature(user)

        def shapes(d):
            return len(docx.Document(io.BytesIO(services.render_file(self.maker, d)[0])).inline_shapes)

        doc = self.draft()
        self.assertEqual(shapes(doc), 0)  # a draft carries no signature at all
        doc = self.submit(doc)
        self.assertEqual(shapes(doc), 1)  # requester only
        self.decide(self.sup, doc)
        self.assertEqual(shapes(self.fresh(doc)), 1)  # a step passed, but the document is not approved yet
        self.decide(self.acc1, doc)
        doc = self.decide(self.mgr, doc)
        self.assertEqual(shapes(doc), 4)  # approved: requester + 3 steps
        rejected = self.submit(self.draft())
        self.decide(self.sup, rejected)
        self.decide(self.acc1, rejected, "reject", comment="no")
        self.assertEqual(self.fresh(rejected).status, S.REJECTED)
        self.assertEqual(shapes(self.fresh(rejected)), 1)  # approved steps of a rejected document stay unsigned

    def test_each_download_shows_the_values_stored_now(self):
        doc = self.draft()
        services.update_draft(self.maker, doc, updated_at=doc.updated_at, data={"pay_to": "ร้านใหม่"})
        self.assertIn("ร้านใหม่", rendered_text(services.render_file(self.maker, self.fresh(doc))[0]))

    def test_excel_template_documents(self):
        tpl = self.import_active(self.fn, "FN-02", "ใบขออนุมัติซื้อ", examples.build_purchase_xlsx(), "p.xlsx")
        self.assertEqual(tpl.kind, "xlsx")
        doc = services.create_draft(
            self.maker, tpl, title="ซื้อสว่าน", data={"vendor": "ร้านเอ", "item_1": "สว่าน", "qty_1": "2", "price_1": "1500.50"}
        )
        self.assertEqual(self.fresh(doc).amount, None)  # no single total field in this template
        self.assertEqual(len(openpyxl.load_workbook(io.BytesIO(services.render_file(self.maker, doc)[0])).active._images), 0)  # a draft is unsigned
        Document.objects.filter(pk=doc.pk).update(submitted_at=timezone.now())
        doc = self.fresh(doc)
        data, name, content_type = services.render_file(self.maker, doc)
        self.assertEqual(name, f"{doc.number}.xlsx")
        ws = openpyxl.load_workbook(io.BytesIO(data)).active
        self.assertEqual((ws["B4"].value, ws["B6"].value, ws["C9"].value, ws["D9"].value, ws["E9"].value), (doc.number, "ร้านเอ", 2, Decimal("1500.5"), '=IF(OR(C9="",D9=""),"",C9*D9)'))
        self.assertEqual(len(ws._images), 1)  # the requester's signature


class TemplateRevisionTests(Base):
    def test_new_revision_does_not_touch_old_documents(self):
        old_doc = self.draft()
        self.assertEqual(old_doc.template, self.tpl)
        changed = docx_bytes(["ฟอร์มใหม่ {{ pay_to }} {{ brand_new }}"])
        rev2 = services.import_template(self.manager, category=self.fn, code="FN-01", name="ใบขอเบิกเงิน v2", file=upload("v2.docx", changed))
        self.assertEqual((rev2.revision, rev2.status), (2, "draft"))
        self.assertEqual(self.draft().template, self.tpl)  # still the active one until switched
        services.activate(self.manager, rev2)
        self.assertEqual(FormTemplate.objects.get(pk=self.tpl.pk).status, "retired")
        new_doc = services.create_draft(self.maker, rev2, title="ใหม่", data={"pay_to": "x", "brand_new": "y"})
        self.assertEqual(new_doc.template, rev2)
        # the old document still pointing at Rev 1 downloads with the old layout and its own data
        old_text = rendered_text(services.render_file(self.maker, old_doc)[0])
        self.assertIn("ใบขอเบิกเงิน", old_text)
        self.assertIn("ลูกปืน", old_text)
        self.assertNotIn("brand_new", old_text)
        new_text = rendered_text(services.render_file(self.maker, new_doc)[0])
        self.assertIn("ฟอร์มใหม่ x y", new_text)
        with self.assertRaises(ValidationError):  # a retired revision cannot start new documents
            services.create_draft(self.maker, self.tpl, title="x")
        # old documents can still be edited and sent with their own revision
        services.update_draft(self.maker, old_doc, updated_at=old_doc.updated_at, title="แก้ได้")
        self.assertEqual(self.submit(old_doc).status, S.IN_REVIEW)

    def test_only_one_active_revision_per_code(self):
        rev2 = services.import_template(self.manager, category=self.fn, code="fn-01", name="v2", file=upload("v2.docx", docx_bytes(["{{ a }}"])))
        services.activate(self.manager, rev2)
        self.assertEqual(sorted(FormTemplate.objects.filter(code="FN-01").values_list("revision", "status")), [(1, "retired"), (2, "active")])
        with self.assertRaises(Conflict):
            services.activate(self.manager, rev2)  # already active
        with self.assertRaises(Conflict):
            services.activate(self.manager, self.tpl)  # retired ones do not come back

    def test_labels_required_and_help_carry_over(self):
        draft = services.import_template(self.manager, category=self.fn, code="FN-09", name="ก", file=upload("a.docx", docx_bytes(["{{ a }} {{ b:money }}"])))
        services.update_template(self.manager, draft, {"fields": [{"name": "a", "label": "ชื่อ", "required": True, "help": "พิมพ์ชื่อ"}], "amount_field": "b"})
        services.activate(self.manager, draft)
        rev2 = services.import_template(self.manager, category=self.fn, code="FN-09", name="ก", file=upload("b.docx", docx_bytes(["{{ c }} {{ a }} {{ b:money }}"])))
        by = {f["name"]: f for f in rev2.fields}
        self.assertEqual((by["a"]["label"], by["a"]["required"], by["a"]["help"]), ("ชื่อ", True, "พิมพ์ชื่อ"))
        self.assertEqual((by["c"]["label"], by["c"]["required"]), ("c", False))
        self.assertEqual(rev2.amount_field, "b")

    def test_import_checks(self):
        def attempt(data=None, filename="a.docx", **kw):
            args = {"category": self.fn, "code": "FN-77", "name": "ทดสอบ", "file": upload(filename, data if data is not None else docx_bytes(["{{ a }}"]))}
            args.update(kw)
            return services.import_template(self.manager, **args)

        with self.assertRaises(AppError) as ctx:
            attempt(docx_bytes(["{{ Bad }} {% x %}", "{{ ok }}"]))
        err = ctx.exception
        self.assertEqual((err.status, err.code, err.field), (400, "template_invalid", "file"))
        self.assertEqual(sorted(e["code"] for e in err.errors), ["bad_name", "statement_not_allowed"])
        self.assertTrue(all(e["field"] == "file" and e["message"].startswith("body:") for e in err.errors))
        self.assertFalse(FormTemplate.objects.filter(code="FN-77").exists())
        for code, kw in {
            "invalid_file_type": {"filename": "a.docm"},
            "invalid_file": {"data": b"nope"},
            "required": {"name": ""},
            "code_invalid": {"code": "no spaces!"},
        }.items():
            with self.subTest(code=code):
                with self.assertRaises(ValidationError) as ctx:
                    attempt(**kw)
                self.assertEqual(ctx.exception.error_list[0].code, code)
        tpl = attempt(xlsx_bytes({"s": {"A1": "{{ a }}"}}), filename="a.xlsx")
        self.assertEqual((tpl.kind, tpl.code, tpl.revision), ("xlsx", "FN-77", 1))
        self.assertTrue(tpl.source.name.startswith("templates/") and tpl.source.name.endswith(".xlsx"))

    def test_update_template_rules(self):
        draft = services.import_template(self.manager, category=self.fn, code="FN-05", name="ก", file=upload("a.docx", docx_bytes(["{{ a }} {{ m:money }} {{ t:text }}"])))
        services.update_template(self.manager, draft, {"name": "ข", "amount_field": "m", "fields": [{"name": "t", "order": -1}, {"name": "a", "label": "เอ"}]})
        draft.refresh_from_db()
        self.assertEqual((draft.name, draft.amount_field, [f["name"] for f in draft.fields]), ("ข", "m", ["t", "a", "m"]))
        for bad, code in (({"amount_field": "a"}, "invalid_choice"), ({"fields": [{"name": "zzz"}]}, "invalid_choice")):
            with self.assertRaises(ValidationError) as ctx:
                services.update_template(self.manager, draft, bad)
            self.assertEqual(ctx.exception.error_list[0].code, code)
        with self.assertRaises(ValidationError) as ctx:
            services.update_template(self.manager, draft, {"fields": [{"name": "a", "label": "ก" * 81}]})
        self.assertEqual(ctx.exception.error_list[0].code, "too_long")
        services.activate(self.manager, draft)
        services.update_template(self.manager, draft, {"name": "ชื่อใหม่"})  # active: the name only
        with self.assertRaises(ValidationError) as ctx:
            services.update_template(self.manager, draft, {"fields": [{"name": "a", "label": "x"}]})
        self.assertEqual(ctx.exception.error_list[0].code, "template_locked")
        with self.assertRaises(ValidationError):
            services.update_template(self.manager, draft, {"amount_field": ""})

    def test_test_render_does_not_save_and_uses_sample_values(self):
        before = (Document.objects.count(), AuditLog.objects.count())
        self.signature(self.manager)
        data, name, _ = services.test_render(self.manager, self.tpl)
        self.assertEqual(name, "FN-TEST.docx")
        text = rendered_text(data)
        self.assertIn("ข้อความตัวอย่าง", text)
        self.assertIn("6,252.50", text)  # the sample money value (1,250.50) in each of the 5 rows
        self.assertIn("หกพันสองร้อยห้าสิบสองบาทห้าสิบสตางค์", text)
        self.assertEqual(len(docx.Document(io.BytesIO(data)).inline_shapes), 4)
        self.assertEqual(Document.objects.count(), before[0])
        data, _, _ = services.test_render(self.manager, self.tpl, {"pay_to": "ค่าที่ให้เอง", "ignored": "x"})
        self.assertIn("ค่าที่ให้เอง", rendered_text(data))
        with self.assertRaises(ValidationError):
            services.test_render(self.manager, self.tpl, {"amount_1": "abc"})
        with self.assertRaises(PermissionDenied):
            services.test_render(self.maker, self.tpl)


class ManageRulesTests(Base):
    def test_template_services_need_manage(self):
        for fn in (
            lambda u: services.import_template(u, category=self.fn, code="X-1", name="x", file=upload("a.docx", docx_bytes(["{{ a }}"]))),
            lambda u: services.update_template(u, self.tpl, {"name": "x"}),
            lambda u: services.activate(u, self.tpl),
            lambda u: services.retire(u, self.tpl),
            lambda u: services.create_category(u, {"name": "x", "prefix": "XX"}),
            lambda u: services.update_category(u, self.fn, {"name": "x"}),
        ):
            for user in (self.maker, self.viewer, self.nobody):
                with self.assertRaises(PermissionDenied):
                    fn(user)

    def test_category_rules(self):
        def error(fn, *args, **kw):
            with self.assertRaises(ValidationError) as ctx:
                fn(self.manager, *args, **kw)
            return ctx.exception.error_list[0].code, ctx.exception.error_list[0].params["field"]

        self.assertEqual(error(services.create_category, {"name": "", "prefix": "ZZ"}), ("required", "name"))
        self.assertEqual(error(services.create_category, {"name": "ก" * 81, "prefix": "ZZ"}), ("too_long", "name"))
        self.assertEqual(error(services.create_category, {"name": "การเงิน", "prefix": "ZZ"}), ("name_taken", "name"))
        for prefix in ("", "a", "A", "ABCDEF", "F1", "ก"):
            self.assertEqual(error(services.create_category, {"name": "ใหม่", "prefix": prefix}), ("prefix_invalid", "prefix"))
        self.assertEqual(error(services.create_category, {"name": "ใหม่", "prefix": "FN"}), ("prefix_taken", "prefix"))
        self.assertEqual(error(services.create_category, {"name": "ใหม่", "prefix": "MR"}), ("prefix_reserved", "prefix"))
        self.assertEqual(error(services.create_category, {"name": "ใหม่", "prefix": "RV"}), ("prefix_reserved", "prefix"))
        self.assertEqual(error(services.create_category, {"name": "ใหม่", "prefix": "ZZ", "group_ids": [99999]}), ("group_not_found", "group_ids"))
        self.assertEqual(error(services.create_category, {"name": "ใหม่", "prefix": "ZZ", "review_route_id": 99999}), ("route_not_found", "review_route_id"))
        self.draft()
        self.assertEqual(error(services.update_category, self.fn, {"prefix": "FM"}), ("prefix_locked", "prefix"))
        services.update_category(self.manager, self.fn, {"prefix": "FN", "name": "การเงิน 2", "is_active": True})  # same prefix is fine
        free = services.create_category(self.manager, {"name": "ว่าง", "prefix": "VV"})
        services.update_category(self.manager, free, {"prefix": "WW", "group_ids": [self.accounting.pk], "review_route_id": self.route.pk, "order": 5})
        free.refresh_from_db()
        self.assertEqual((free.prefix, free.order, free.review_route, list(free.groups.all())), ("WW", 5, self.route, [self.accounting]))
        services.update_category(self.manager, free, {"review_route_id": None, "group_ids": []})
        free.refresh_from_db()
        self.assertEqual((free.review_route, free.groups.count()), (None, 0))

    def test_numbers_use_the_category_prefix(self):
        self.assertTrue(self.draft().number.startswith("FN-"))
        self.assertTrue(self.draft(template=self.memo, data={}).number.startswith("GN-"))


class SyncJobTests(Base):
    """documents.sync_reviews fixes a document whose review signal was lost."""

    def decide_without_signals(self, user, doc, decision="approve", **kw):
        review = self.review_of(doc)
        kw.setdefault("version", review.version)
        if decision != "approve":
            kw.setdefault("comment", "ขอแก้ตามนี้")
        review_services.decide(user, review, decision=decision, **kw)  # on-commit callbacks never run
        return self.fresh(doc)

    def test_fixes_documents_whose_signal_was_lost(self):
        from documents import jobs

        changes = self.submit()
        self.decide_without_signals(self.sup, changes, "changes")
        approved = self.approve_all(self.submit(self.draft(user=self.maker2), user=self.maker2))
        self.assertEqual(approved.status, S.APPROVED)  # control: signals ran
        lost = self.submit(self.draft(user=self.maker2), user=self.maker2)
        for user in (self.sup, self.acc1, self.mgr):
            self.decide_without_signals(user, lost)
        rejected = self.submit(self.draft(user=self.maker2), user=self.maker2)
        self.decide_without_signals(self.sup, rejected, "reject")
        self.assertEqual(
            [self.fresh(d).status for d in (changes, lost, rejected)], [S.IN_REVIEW] * 3
        )
        self.assertEqual(jobs.sync_with_reviews(), 3)
        self.assertEqual(self.fresh(changes).status, S.CHANGES)
        self.assertEqual(self.fresh(lost).status, S.APPROVED)
        self.assertEqual(self.fresh(rejected).status, S.REJECTED)
        self.assertEqual(len(self.notifications_for(self.maker, "documents.changes")), 1)
        self.assertEqual(self.events(lost)[-1], "review_approved")
        self.assertEqual(jobs.sync_with_reviews(), 0)  # nothing left to fix, nothing notified twice
        self.assertEqual(len(self.notifications_for(self.maker2, "documents.approved")), 2)

    def test_leaves_healthy_documents_alone(self):
        from documents import jobs

        waiting = self.submit()
        sent_back = self.decide(self.sup, self.submit(self.draft(user=self.maker2), user=self.maker2), "changes")
        self.assertEqual(jobs.sync_with_reviews(), 0)
        self.assertEqual(self.fresh(waiting).status, S.IN_REVIEW)
        self.assertEqual(self.fresh(sent_back).status, S.CHANGES)

    def test_job_is_registered_and_runs(self):
        from core import jobs as core_jobs

        core_jobs.autodiscover()
        self.assertEqual(core_jobs.REGISTRY["documents.sync_reviews"].every_minutes, 15)
        doc = self.submit()
        self.decide_without_signals(self.sup, doc, "reject")
        core_jobs.run_due(force=["documents.sync_reviews"])
        self.assertEqual(self.fresh(doc).status, S.REJECTED)
