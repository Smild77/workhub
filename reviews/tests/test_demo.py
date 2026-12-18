import io
import shutil

from django.core.management import call_command
from django.test import TestCase, override_settings

from core.models import Attachment
from reviews.models import ReviewDelegate, ReviewRequest, ReviewRoute

from .base import TEMP_MEDIA


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class SeedDemoTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def seed(self, *args):
        call_command("seed_demo", *args, stdout=io.StringIO())

    def test_seed_creates_every_state_and_reset_starts_over(self):
        self.seed("--reset")
        states = sorted(ReviewRequest.objects.values_list("status", flat=True))
        self.assertEqual(
            sorted(set(states)), ["approved", "cancelled", "changes", "in_review", "rejected"]
        )
        self.assertEqual(ReviewRoute.objects.count(), 2)
        self.assertEqual(ReviewDelegate.objects.count(), 1)
        self.assertTrue(ReviewRequest.objects.filter(version=2, status="in_review").exists())
        self.assertGreater(Attachment.objects.filter(module="review").count(), 5)
        count = ReviewRequest.objects.count()
        self.seed()  # already there: nothing is added
        self.assertEqual(ReviewRequest.objects.count(), count)
        self.seed("--reset")  # wipes and rebuilds without clashes
        self.assertEqual(ReviewRequest.objects.count(), count)
        self.assertEqual(ReviewRoute.objects.count(), 2)
        self.assertEqual(ReviewRequest.objects.order_by("id").first().number[-4:], "0001")
