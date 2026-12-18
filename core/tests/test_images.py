import io
import shutil
import tempfile

from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image

from core import services
from core.images import MAX_SIDE, shrink_image

from .test_core import make_user

TEMP_MEDIA = tempfile.mkdtemp()


def image_bytes(size=(3000, 2000), fmt="JPEG", mode="RGB", noise=True, exif_orientation=None):
    img = Image.effect_noise(size, 80).convert(mode) if noise else Image.new(mode, size, (200, 30, 30)[: len(mode)])
    out = io.BytesIO()
    kwargs = {"quality": 98} if fmt == "JPEG" else {}
    if exif_orientation:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation
        kwargs["exif"] = exif
    img.save(out, fmt, **kwargs)
    return out.getvalue()


def upload(name, data, content_type="image/jpeg"):
    return SimpleUploadedFile(name, data, content_type=content_type)


class ShrinkImageTests(TestCase):
    def test_big_photo_is_resized_to_1600(self):
        f = upload("big.jpg", image_bytes((3200, 2400)))
        out = shrink_image(f)
        img = Image.open(out)
        self.assertEqual(max(img.size), MAX_SIDE)
        self.assertEqual(img.size, (1600, 1200))  # aspect kept
        self.assertEqual(img.format, "JPEG")
        self.assertLess(out.size, f.size)

    def test_small_photo_is_untouched(self):
        data = image_bytes((400, 300), noise=False)
        f = upload("small.jpg", data)
        self.assertIs(shrink_image(f), f)
        self.assertEqual(f.read(), data)

    def test_heavy_file_with_small_pixels_is_recompressed(self):
        f = upload("heavy.jpg", image_bytes((1500, 1000)))  # noisy: well over 600 KB
        self.assertGreater(f.size, 600 * 1024)
        out = shrink_image(f)
        self.assertLess(out.size, f.size)
        self.assertEqual(Image.open(out).size, (1500, 1000))

    def test_exif_orientation_is_applied(self):
        f = upload("rot.jpg", image_bytes((2400, 1200), exif_orientation=6))  # needs 90 deg turn
        img = Image.open(shrink_image(f))
        self.assertEqual(img.size[1] > img.size[0], True)

    def test_png_with_transparency_stays_png(self):
        f = upload("logo.png", image_bytes((2400, 1800), "PNG", "RGBA"), "image/png")
        out = shrink_image(f)
        self.assertTrue(out.name.endswith(".png"))
        img = Image.open(out)
        self.assertEqual(img.format, "PNG")
        self.assertEqual(img.mode, "RGBA")
        self.assertEqual(max(img.size), MAX_SIDE)

    def test_opaque_png_becomes_jpeg(self):
        f = upload("shot.png", image_bytes((2400, 1800), "PNG", "RGB"), "image/png")
        out = shrink_image(f)
        self.assertTrue(out.name.endswith(".jpg"))
        self.assertEqual(Image.open(out).format, "JPEG")

    def test_bad_image_falls_back_to_original(self):
        f = upload("broken.jpg", b"\xff\xd8\xff not really a jpeg" * 100)
        self.assertIs(shrink_image(f), f)
        self.assertEqual(f.tell(), 0)

    def test_non_images_pass_through(self):
        f = upload("a.pdf", b"%PDF-1.4", "application/pdf")
        self.assertIs(shrink_image(f), f)


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class SaveAttachmentsShrinkTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        self.user = make_user("u")
        self.parent = Group.objects.create(name="parent")

    def test_saved_image_is_small_and_size_matches(self):
        f = upload("IMG_0001.JPG", image_bytes((3200, 2400)))
        att = services.save_attachments(self.parent, [f], "maintenance", self.user, kind="before")[0]
        self.assertEqual(att.original_name, "IMG_0001.JPG")
        self.assertEqual(att.size, att.file.size)
        self.assertLess(att.size, f.size)
        att.file.open("rb")
        self.assertEqual(max(Image.open(att.file).size), MAX_SIDE)

    def test_extension_fixed_when_reencoded(self):
        f = upload("screenshot.png", image_bytes((2400, 1800), "PNG", "RGB"), "image/png")
        att = services.save_attachments(self.parent, [f], "maintenance", self.user)[0]
        self.assertEqual(att.original_name, "screenshot.jpg")
        self.assertTrue(att.file.name.endswith(".jpg"))

    def test_fake_jpeg_is_stored_as_is(self):
        f = upload("a.jpg", b"\xff\xd8\xff fake")
        att = services.save_attachments(self.parent, [f], "maintenance", self.user)[0]
        self.assertEqual(att.size, len(b"\xff\xd8\xff fake"))
        self.assertEqual(att.original_name, "a.jpg")
