import io

from django.core.management import call_command
from django.test import TestCase

from core.models import Attachment
from core.testing import IsolatedStorageMixin
from reviews.models import ReviewDelegate, ReviewRequest, ReviewRoute


class SeedDemoTests(IsolatedStorageMixin, TestCase):
    def seed(self, *args):
        call_command("seed_demo", *args, stdout=io.StringIO())

    def test_seed_creates_every_state_and_reset_starts_over(self):
        self.seed("--reset", "--i-know")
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
        self.seed("--reset", "--i-know")  # wipes and rebuilds without clashes
        self.assertEqual(ReviewRequest.objects.count(), count)
        self.assertEqual(ReviewRoute.objects.count(), 2)
        self.assertEqual(ReviewRequest.objects.order_by("id").first().number[-4:], "0001")
