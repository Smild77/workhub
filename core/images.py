"""
Downsizing of photos on upload.

Phones take 4-12 MB photos; nobody needs that to see a broken belt. Large
JPEG/PNG/WebP files are re-encoded at most 1600 px on the long side.
"""

from __future__ import annotations

import io
import logging
import os
import warnings

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile

log = logging.getLogger(__name__)

MAX_SIDE = 1600
# Chosen on purpose (the first plan said ~300 KB): anything up to 600 KB and 1600 px is
# good enough for a photo of a broken part, and is only re-encoded when it carries EXIF.
MAX_BYTES = 600 * 1024
JPEG_QUALITY = 82  # fixed, no search for a target size
SHRINKABLE = {".jpg", ".jpeg", ".png", ".webp"}
MAX_PIXELS = 40_000_000  # decoding 40 MP needs ~120-160 MB; more is refused before decoding
PILLOW_PIXEL_LIMIT = 50_000_000  # Pillow itself warns above this and refuses at twice this


def _too_large() -> ValidationError:
    return ValidationError(
        "The picture has too many pixels (max 40 megapixels). Reduce it and try again.",
        code="image_too_large",
        params={"field": "files"},
    )


def open_checked(uploaded_file):
    """Image.open() + size check, before anything is decoded. Raises ValidationError
    image_too_large (also when Pillow suspects a decompression bomb); other errors
    (not an image, corrupt) are left to the caller."""
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = PILLOW_PIXEL_LIMIT
    uploaded_file.seek(0)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            img = Image.open(uploaded_file)
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise _too_large() from exc
    if img.size[0] * img.size[1] > MAX_PIXELS:
        raise _too_large()
    return img


def check_upload(uploaded_file) -> None:
    """Cheap pre-check used by validate_upload: refuse huge pictures. Anything else that
    is wrong with the image is not an error here (shrink_image keeps such files as they are)."""
    ext = os.path.splitext(getattr(uploaded_file, "name", "") or "")[1].lower()
    if ext not in SHRINKABLE:
        return
    try:
        open_checked(uploaded_file)  # (not closed: that would close the upload too)
    except ValidationError:
        raise
    except Exception:  # noqa: BLE001 - not a readable image: stored as is
        pass
    finally:
        try:
            uploaded_file.seek(0)
        except Exception:  # noqa: BLE001
            pass


def shrink_image(uploaded_file):
    """Return a smaller copy of an uploaded image as a ContentFile whose name
    has the right extension, or the original object when nothing is needed or
    anything goes wrong (a bad image must never break an upload).

    Shrunk when the file is over 600 KB or its long side is over 1600 px:
    resized to at most 1600 px (aspect kept, EXIF orientation applied) and
    re-encoded as JPEG quality 82. A PNG with transparency stays PNG.
    A small picture that carries EXIF (GPS, camera, ...) is re-saved without it.
    More than 40 megapixels raises ValidationError image_too_large.
    """
    name = getattr(uploaded_file, "name", "") or ""
    stem, ext = os.path.splitext(os.path.basename(name))
    if ext.lower() not in SHRINKABLE:
        return uploaded_file
    try:
        from PIL import Image, ImageOps

        img = open_checked(uploaded_file)
    except ValidationError:
        raise
    except Exception as exc:  # noqa: BLE001 - corrupt/unsupported image: keep the original
        return _keep(uploaded_file, name, exc)
    try:
        has_exif = bool(img.getexif()) or "exif" in img.info or "xmp" in img.info
        size = getattr(uploaded_file, "size", 0) or 0
        too_big_file = size > MAX_BYTES
        too_big_px = max(img.size) > MAX_SIDE
        if not (too_big_file or too_big_px or has_exif):
            uploaded_file.seek(0)
            return uploaded_file

        if img.format == "JPEG" and too_big_px:
            img.draft("RGB", (MAX_SIDE, MAX_SIDE))  # let the decoder scale down while reading
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            img.load()
        fmt = img.format
        img = ImageOps.exif_transpose(img)  # a copy without the orientation tag
        img.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)

        has_alpha = img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)
        out = io.BytesIO()
        strip_only = not (too_big_file or too_big_px)  # small picture, only the EXIF must go
        if strip_only and fmt in ("PNG", "WEBP"):
            img.save(out, fmt, **({"optimize": True} if fmt == "PNG" else {"quality": JPEG_QUALITY}))
            new_ext = ".png" if fmt == "PNG" else ".webp"
        elif has_alpha and ext.lower() == ".png":
            img.convert("RGBA").save(out, "PNG", optimize=True)
            new_ext = ".png"
        else:
            if has_alpha:  # WebP with transparency -> flatten on white
                rgba = img.convert("RGBA")
                flat = Image.new("RGB", rgba.size, (255, 255, 255))
                flat.paste(rgba, mask=rgba.split()[-1])
                img = flat
            img.convert("RGB").save(out, "JPEG", quality=JPEG_QUALITY, optimize=True)  # no exif= : metadata dropped
            new_ext = ".jpg"

        data = out.getvalue()
        # Re-encoding can make a small file bigger; keep the original then (unless it must lose its EXIF).
        if len(data) >= size and not too_big_px and not has_exif:
            uploaded_file.seek(0)
            return uploaded_file
        return ContentFile(data, name=stem + new_ext)
    except ValidationError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise _too_large() from exc
    except Exception as exc:  # noqa: BLE001 - corrupt/unsupported image: keep the original
        return _keep(uploaded_file, name, exc)


def _keep(uploaded_file, name, exc):
    log.warning("Could not shrink image %r (%s), keeping the original", name, exc)
    try:
        uploaded_file.seek(0)
    except Exception:  # noqa: BLE001
        pass
    return uploaded_file
