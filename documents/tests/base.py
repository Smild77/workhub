import shutil
import tempfile
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from core.models import Level, ModuleAccess, Notification, Profile
from documents import examples, services
from documents.models import Category, Document
from reviews import services as review_services
from reviews.models import ReviewRequest

from .files import png_bytes

User = get_user_model()
TEMP_MEDIA = tempfile.mkdtemp()
PASSWORD = "pw-123456-xyz"


def access(group_name, docs=None, review=None):
    g, _ = Group.objects.get_or_create(name=group_name)
    for module, level in (("documents", docs), ("review", review)):
        if level is not None:
            ModuleAccess.objects.update_or_create(group=g, module=module, defaults={"level": level})
    return g


def upload(name, data):
    return SimpleUploadedFile(name, data, content_type="application/octet-stream")


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class Base(TestCase):
    """Cast (documents level / review level):
      maker, maker2   USE / USE      write documents
      other           USE / USE      not involved in anything
      sup             VIEW / USE     review step 1 (all)
      acc1, acc2      USE / USE      group "ฝ่ายบัญชี": review step 2 (any) and sees every document of category FN
      mgr             VIEW / VIEW    review step 3 (all)
      manager         MANAGE / MANAGE
      viewer          VIEW / -       sees only what is his
      reviewer_only   - / USE        a reviewer with no access to the documents module
      nobody          - / -
    Category FN (review route "ซื้อ": sup -> accounting group (any) -> mgr), category GN (no review).
    Template FN-01 = the expense example (Word, active), GN-01 = the memo example (Word, active).
    """

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        cache.clear()
        prod = access("ฝ่ายผลิต", Level.USE, Level.USE)
        chief = access("หัวหน้า", Level.VIEW, Level.USE)
        self.accounting = access("ฝ่ายบัญชี", Level.USE, Level.USE)
        execs = access("ผู้บริหาร", Level.VIEW, Level.VIEW)
        admins = access("ผู้ดูแล", Level.MANAGE, Level.MANAGE)
        viewers = access("ดูอย่างเดียว", Level.VIEW, None)
        reviewers = access("ผู้รีวิวล้วน", None, Level.USE)
        self.maker = self.user("maker", prod)
        self.maker2 = self.user("maker2", prod)
        self.other = self.user("other", prod)
        self.sup = self.user("sup", chief)
        self.acc1 = self.user("acc1", self.accounting)
        self.acc2 = self.user("acc2", self.accounting)
        self.mgr = self.user("mgr", execs)
        self.manager = self.user("manager", admins)
        self.viewer = self.user("viewer", viewers)
        self.reviewer_only = self.user("reviewer_only", reviewers)
        self.nobody = self.user("nobody")
        self.route = review_services.create_route(
            self.manager,
            {
                "name": "ซื้อ",
                "steps": [
                    {"name": "หัวหน้างาน", "rule": "all", "reviewer_ids": [self.sup.pk]},
                    {"name": "บัญชี", "rule": "any", "group_id": self.accounting.pk},
                    {"name": "ผู้จัดการ", "rule": "all", "reviewer_ids": [self.mgr.pk]},
                ],
            },
        )
        self.fn = services.create_category(
            self.manager,
            {"name": "การเงิน", "prefix": "FN", "review_route_id": self.route.pk, "group_ids": [self.accounting.pk]},
        )
        self.gn = services.create_category(self.manager, {"name": "ทั่วไป", "prefix": "GN"})
        self.tpl = self.import_active(self.fn, "FN-01", "ใบขอเบิกเงิน", examples.build_expense_docx(), "e.docx")
        self.memo = self.import_active(self.gn, "GN-01", "บันทึกข้อความ", examples.build_memo_docx(), "m.docx")
        self.signature(self.maker)

    # -- helpers ---------------------------------------------------------------------------------

    def user(self, username, *groups):
        u = User.objects.create_user(username, password=PASSWORD, first_name=username.title())
        u.groups.add(*groups)
        return u

    def signature(self, user, color=(10, 40, 160, 255)):
        Profile.for_user(user).signature.save(f"{user.username}.png", ContentFile(png_bytes(color)))

    def import_active(self, category, code, name, data, filename):
        tpl = services.import_template(self.manager, category=category, code=code, name=name, file=upload(filename, data))
        return services.activate(self.manager, tpl)

    VALUES = {
        "pay_to": "ร้านวัสดุ",
        "purpose": "ซื้ออะไหล่\nเร่งด่วน",
        "item_1": "ลูกปืน",
        "amount_1": "1200",
        "item_2": "สายพาน",
        "amount_2": "50.50",
        "pay_method": "เงินสด",
        "receipt_attached": True,
    }

    def draft(self, user=None, template=None, **kw):
        data = {"title": "เบิกค่าอะไหล่", "data": dict(self.VALUES) if (template or self.tpl) is self.tpl else {}}
        data.update(kw)
        return services.create_draft(user or self.maker, template or self.tpl, **data)

    def submit(self, doc=None, user=None, **kw):
        doc = doc or self.draft()
        doc.refresh_from_db()
        return services.submit(user or self.maker, doc, updated_at=doc.updated_at, **kw)

    def fresh(self, doc):
        return Document.objects.get(pk=doc.pk)

    def review_of(self, doc):
        return ReviewRequest.objects.get(pk=self.fresh(doc).review_id)

    def decide(self, user, doc, decision="approve", **kw):
        """A review decision, with the after-commit signals run like they are in production."""
        review = self.review_of(doc)
        kw.setdefault("version", review.version)
        if decision != "approve":
            kw.setdefault("comment", "ขอแก้ตามนี้")
        with self.captureOnCommitCallbacks(execute=True):
            review_services.decide(user, review, decision=decision, **kw)
        return self.fresh(doc)

    def approve_all(self, doc):
        self.decide(self.sup, doc)
        self.decide(self.acc1, doc)
        return self.decide(self.mgr, doc)

    def notifications_for(self, user, code=None):
        qs = Notification.objects.filter(recipient=user, module="documents").order_by("id")
        if code:
            qs = qs.filter(code=code)
        return list(qs)

    def events(self, doc):
        return list(self.fresh(doc).events.values_list("code", flat=True))

    def delegate(self, owner, delegate):
        today = timezone.localdate()
        return review_services.create_delegation(
            owner, delegate=delegate, start_date=today, end_date=today + timedelta(days=2)
        )
