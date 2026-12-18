"""
Downsizing of photos on upload.

Phones take 4-12 MB photos; nobody needs that to see a broken belt. Large
JPEG/PNG/WebP files are re-encoded at most 1600 px on the long side.
"""

from __future__ import annotations

import io
import logging
import os

from django.core.files.base import ContentFile

log = logging.getLogger(__name__)

MAX_SIDE = 1600
MAX_BYTES = 600 * 1024
JPEG_QUALITY = 82
SHRINKABLE = {".jpg", ".jpeg", ".png", ".webp"}


def shrink_image(uploaded_file):
    """Return a smaller copy of an uploaded image as a ContentFile whose name
    has the right extension, or the original object when nothing is needed or
    anything goes wrong (a bad image must never break an upload).

    Shrunk when the file is over 600 KB or its long side is over 1600 px:
    resized to at most 1600 px (aspect kept, EXIF orientation applied) and
    re-encoded as JPEG quality 82. A PNG with transparency stays PNG.
    """
    name = getattr(uploaded_file, "name", "") or ""
    stem, ext = os.path.splitext(os.path.basename(name))
    if ext.lower() not in SHRINKABLE:
        return uploaded_file
    try:
        from PIL import Image, ImageOps

        uploaded_file.seek(0)
        img = Image.open(uploaded_file)
        img.load()
        too_big_file = (getattr(uploaded_file, "size", 0) or 0) > MAX_BYTES
        too_big_px = max(img.size) > MAX_SIDE
        if not (too_big_file or too_big_px):
            uploaded_file.seek(0)
            return uploaded_file

        img = ImageOps.exif_transpose(img)
        img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)

        has_alpha = img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)
        out = io.BytesIO()
        if has_alpha and ext.lower() == ".png":
            img.convert("RGBA").save(out, "PNG", optimize=True)
            new_ext = ".png"
        else:
            if has_alpha:  # WebP with transparency -> flatten on white
                rgba = img.convert("RGBA")
                flat = Image.new("RGB", rgba.size, (255, 255, 255))
                flat.paste(rgba, mask=rgba.split()[-1])
                img = flat
            img.convert("RGB").save(out, "JPEG", quality=JPEG_QUALITY, optimize=True)
            new_ext = ".jpg"

        data = out.getvalue()
        # Re-encoding can make a small file bigger; keep the original then.
        if len(data) >= (getattr(uploaded_file, "size", 0) or 0) and not too_big_px:
            uploaded_file.seek(0)
            return uploaded_file
        return ContentFile(data, name=stem + new_ext)
    except Exception as exc:  # noqa: BLE001 - corrupt/unsupported image: keep the original
        log.warning("Could not shrink image %r (%s), keeping the original", name, exc)
        try:
            uploaded_file.seek(0)
        except Exception:  # noqa: BLE001
            pass
        return uploaded_file
