import io

from django.core.management import call_command
from django.test import TestCase

from core.models import DocumentCounter
from core.testing import IsolatedStorageMixin
from documents.models import Category, Document, FormTemplate

class SeedDemoTests(IsolatedStorageMixin, TestCase):
    def seed(self, *args):
        call_command("seed_demo", *args, stdout=io.StringIO())

    def test_seed_makes_every_state_and_reset_starts_over(self):
        self.seed("--reset", "--i-know")
        states = set(Document.objects.values_list("status", flat=True))
        self.assertEqual(states, {"draft", "in_review", "changes", "approved", "rejected", "cancelled", "done"})
        self.assertEqual(Category.objects.count(), 3)
        self.assertEqual(FormTemplate.objects.filter(status="active").count(), 3)
        approved = Document.objects.get(status="approved")
        self.assertEqual(approved.review.status, "approved")
        count = Document.objects.count()
        self.seed()  # already there: nothing added
        self.assertEqual(Document.objects.count(), count)
        self.seed("--reset", "--i-know")  # wipes and rebuilds without number clashes
        self.assertEqual(Document.objects.count(), count)
        self.assertTrue(Document.objects.filter(number__endswith="0001").exists())
        self.assertEqual(DocumentCounter.objects.filter(key__startswith="FN-").count(), 1)

    def test_demo_documents_can_be_downloaded_with_signatures(self):
        from documents import services

        self.seed("--reset", "--i-know")
        doc = Document.objects.get(status="approved")
        data, name, _ = services.render_file(doc.requester, doc)
        self.assertTrue(data.startswith(b"PK"))

    def test_reset_refuses_without_debug_or_flag(self):
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError):
            self.seed("--reset")
        with self.settings(DEBUG=True):
            self.seed("--reset")
