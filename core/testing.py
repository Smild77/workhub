"""Test helpers shared by every app's tests (not imported by production code).

`IsolatedStorageMixin` gives each test class its own MEDIA_ROOT and cache, so tests that save
files (signatures, attachments, rendered documents) never share a folder or a cache with other
classes, other worker processes (`manage.py test --parallel N`), or the real `media/` folder.
"""

import shutil
import tempfile
from pathlib import Path

from django.test import override_settings


class IsolatedStorageMixin:
    """Put it first in the bases of a TestCase: `class Base(IsolatedStorageMixin, TestCase)`.
    MEDIA_ROOT is a new temporary folder per class (removed afterwards); the cache is a
    private in-memory one, so nothing is shared through files either."""

    @classmethod
    def setUpClass(cls):
        root = Path(tempfile.mkdtemp(prefix="workhub-test-"))
        cls.addClassCleanup(shutil.rmtree, root, True)
        cls.media_root = root / "media"
        cls.media_root.mkdir()
        override = override_settings(
            MEDIA_ROOT=cls.media_root,
            CACHES={
                "default": {
                    "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                    "LOCATION": f"workhub-test-{root.name}",
                }
            },
        )
        override.enable()
        cls.addClassCleanup(override.disable)
        super().setUpClass()
