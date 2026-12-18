import io
import shutil

from django.core.management import call_command
from django.test import TestCase, override_settings

from core.models import DocumentCounter
from documents.models import Category, Document, FormTemplate
from reviews.tests.base import TEMP_MEDIA


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class SeedDemoTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def seed(self, *args):
        call_command("seed_demo", *args, stdout=io.StringIO())

    def test_seed_makes_every_state_and_reset_starts_over(self):
        self.seed("--reset")
        states = set(Document.objects.values_list("status", flat=True))
        self.assertEqual(states, {"draft", "in_review", "changes", "approved", "rejected", "cancelled", "done"})
        self.assertEqual(Category.objects.count(), 3)
        self.assertEqual(FormTemplate.objects.filter(status="active").count(), 3)
        approved = Document.objects.get(status="approved")
        self.assertEqual(approved.review.status, "approved")
        count = Document.objects.count()
        self.seed()  # already there: nothing added
        self.assertEqual(Document.objects.count(), count)
        self.seed("--reset")  # wipes and rebuilds without number clashes
        self.assertEqual(Document.objects.count(), count)
        self.assertTrue(Document.objects.filter(number__endswith="0001").exists())
        self.assertEqual(DocumentCounter.objects.filter(key__startswith="FN-").count(), 1)

    def test_demo_documents_can_be_downloaded_with_signatures(self):
        from documents import services

        self.seed("--reset")
        doc = Document.objects.get(status="approved")
        data, name, _ = services.render_file(doc.requester, doc)
        self.assertTrue(data.startswith(b"PK"))
