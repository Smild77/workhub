import shutil
import tempfile
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from core.models import Level, ModuleAccess, Notification
from reviews import services
from reviews.models import MODULE, ReviewRequest

User = get_user_model()
TEMP_MEDIA = tempfile.mkdtemp()
PASSWORD = "pw-123456-xyz"


def group(name, level):
    g, _ = Group.objects.get_or_create(name=name)
    if level is not None:
        ModuleAccess.objects.update_or_create(group=g, module=MODULE, defaults={"level": level})
    return g


def pdf(name="doc.pdf", data=b"%PDF-1.4 test"):
    return SimpleUploadedFile(name, data, content_type="application/pdf")


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class Base(TestCase):
    """Cast:
      submitter, submitter2   USE   (production)
      other                   USE   (not involved in anything)
      sup                     USE   step 1 reviewer (all)
      acc1, acc2              USE   group "ฝ่ายบัญชี" (step 2, any)
      mgr                     VIEW  step 3 reviewer (all) - an executive who only approves
      manager                 MANAGE  sees everything, not a reviewer
      nobody                  no review access at all
    Route "ซื้อ": sup (all) -> accounting group (any) -> mgr (all)
    """

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        cache.clear()
        prod = group("ฝ่ายผลิต", Level.USE)
        chief = group("หัวหน้า", Level.USE)
        self.accounting = group("ฝ่ายบัญชี", Level.USE)
        execs = group("ผู้บริหาร", Level.VIEW)
        admins = group("ผู้ดูแลรีวิว", Level.MANAGE)
        self.submitter = self.user("submitter", prod)
        self.submitter2 = self.user("submitter2", prod)
        self.other = self.user("other", prod)
        self.sup = self.user("sup", chief)
        self.acc1 = self.user("acc1", self.accounting)
        self.acc2 = self.user("acc2", self.accounting)
        self.mgr = self.user("mgr", execs)
        self.manager = self.user("manager", admins)
        self.nobody = self.user("nobody")
        self.route = services.create_route(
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

    def user(self, username, *groups):
        u = User.objects.create_user(username, password=PASSWORD, first_name=username.title())
        u.groups.add(*groups)
        return u

    def submit(self, user=None, **kw):
        """Submit through the "ซื้อ" route (or custom `steps=`)."""
        data = {"title": "ขอซื้อลูกปืน", "route": self.route}
        data.update(kw)
        if kw.get("steps") is not None:
            data["route"] = None
        return services.submit(user or self.submitter, **data)

    def custom(self, steps, user=None, **kw):
        return services.submit(user or self.submitter, title="เรื่องกำหนดเอง", steps=steps, **kw)

    def decide(self, user, review, decision="approve", **kw):
        review.refresh_from_db()
        kw.setdefault("version", review.version)
        if decision != "approve":
            kw.setdefault("comment", "ขอแก้ตามนี้")
        return services.decide(user, review, decision=decision, **kw)

    def reload(self, review):
        return ReviewRequest.objects.get(pk=review.pk)

    def step(self, review, order):
        return review.steps.get(order=order)

    def decisions(self, review, order):
        return {a.reviewer.username: a.decision for a in self.step(review, order).assignments.select_related("reviewer")}

    def delegate(self, owner, delegate, start=0, end=3, **kw):
        today = timezone.localdate()
        return services.create_delegation(
            owner, delegate=delegate, start_date=today + timedelta(days=start), end_date=today + timedelta(days=end), **kw
        )

    def notifications_for(self, user, code=None):
        qs = Notification.objects.filter(recipient=user).order_by("id")
        if code:
            qs = qs.filter(code=code)
        return list(qs)

    def codes_for(self, user):
        return [n.code for n in self.notifications_for(user)]
