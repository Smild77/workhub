import io
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image

from core.models import Profile
from core.tests.test_api import ApiTestCase, make_user

MEDIA = tempfile.mkdtemp()


def png_bytes(size=(4, 4)):
    buf = io.BytesIO()
    Image.new("RGB", size, "black").save(buf, "PNG")
    return buf.getvalue()


@override_settings(MEDIA_ROOT=MEDIA)
class SignatureApiTests(ApiTestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def upload(self, name="sig.png", data=None, content_type="image/png"):
        token = self.csrf()
        f = SimpleUploadedFile(name, png_bytes() if data is None else data, content_type=content_type)
        return self.client.post("/api/me/signature", {"file": f}, HTTP_X_CSRFTOKEN=token)

    def test_needs_login(self):
        self.assertEqual(self.upload().status_code, 401)
        self.assertEqual(self.client.delete("/api/me/signature", HTTP_X_CSRFTOKEN=self.csrf()).status_code, 401)

    def test_upload_and_replace(self):
        user = make_user()
        self.login()
        r = self.upload()
        self.assertEqual(r.status_code, 200, r.content)
        profile = Profile.for_user(user)
        first = profile.signature.name
        self.assertTrue(first)
        self.assertTrue(self.client.get("/api/me").json()["has_signature"])
        self.assertEqual(self.client.get("/api/me/signature").status_code, 200)
        self.assertEqual(self.upload("again.webp").status_code, 200)
        profile.refresh_from_db()
        self.assertNotEqual(profile.signature.name, first)
        self.assertFalse(profile.signature.storage.exists(first))  # old file removed

    def test_rejects_wrong_type(self):
        make_user()
        self.login()
        r = self.upload("sig.gif", content_type="image/gif")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["errors"][0]["code"], "invalid_file_type")
        self.assertEqual(r.json()["errors"][0]["field"], "file")
        r = self.upload("fake.png", data=b"not an image")
        self.assertEqual(r.json()["errors"][0]["code"], "invalid_file_type")

    def test_rejects_big_file(self):
        make_user()
        self.login()
        r = self.upload(data=png_bytes() + b"0" * (1024 * 1024))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["errors"][0]["code"], "file_too_large")

    def test_csrf_enforced(self):
        make_user()
        self.login()
        f = SimpleUploadedFile("sig.png", png_bytes(), content_type="image/png")
        self.assertEqual(self.client.post("/api/me/signature", {"file": f}).status_code, 403)

    def test_delete(self):
        user = make_user()
        self.login()
        self.upload()
        r = self.client.delete("/api/me/signature", HTTP_X_CSRFTOKEN=self.csrf())
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Profile.for_user(user).signature)
        self.assertEqual(self.client.get("/api/me/signature").status_code, 404)
        # deleting again is harmless
        self.assertEqual(self.client.delete("/api/me/signature", HTTP_X_CSRFTOKEN=self.csrf()).status_code, 200)
