"""Safety checks on an uploaded template, done on the zip directory BEFORE any
library parses the file (a zip bomb must never reach lxml/openpyxl)."""

from __future__ import annotations

import io
import os
import zipfile

from django.core.exceptions import ValidationError

MAX_BYTES = 10 * 1024 * 1024
MAX_UNCOMPRESSED = 100 * 1024 * 1024
MAX_ENTRIES = 5000

KINDS = {".docx": "docx", ".xlsx": "xlsx"}
MAIN_PART = {"docx": "word/document.xml", "xlsx": "xl/workbook.xml"}
MAIN_CONTENT_TYPE = {
    "docx": "wordprocessingml.document.main+xml",
    "xlsx": "spreadsheetml.sheet.main+xml",
}


def _invalid(message: str, code: str) -> ValidationError:
    return ValidationError(message, code=code, params={"field": "file"})


def check_zip(data: bytes, kind: str) -> None:
    """Raise ValidationError unless `data` is a sane zip of the given kind."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        infos = zf.infolist()
    except (zipfile.BadZipFile, OSError, ValueError, EOFError):
        raise _invalid("This is not a valid .%s file" % kind, "invalid_file") from None
    with zf:
        if len(infos) > MAX_ENTRIES:
            raise _invalid("The file has too many parts", "invalid_file")
        if sum(i.file_size for i in infos) > MAX_UNCOMPRESSED:
            raise _invalid("The file is too large once unpacked (max 100 MB)", "uncompressed_too_large")
        if any(i.flag_bits & 0x1 for i in infos):
            raise _invalid("Encrypted files are not supported", "invalid_file")
        names = {i.filename for i in infos}
        if "[Content_Types].xml" not in names or MAIN_PART[kind] not in names:
            raise _invalid("This is not a valid .%s file" % kind, "invalid_file")
        if any(n.lower().endswith("vbaproject.bin") for n in names):
            raise _invalid("Files with macros are not accepted", "invalid_file_type")
        info = zf.getinfo("[Content_Types].xml")
        if info.file_size > 1024 * 1024:
            raise _invalid("This is not a valid .%s file" % kind, "invalid_file")
        content_types = zf.read("[Content_Types].xml").decode("utf-8", "replace")
    if "macroEnabled" in content_types:
        raise _invalid("Files with macros are not accepted", "invalid_file_type")
    if MAIN_CONTENT_TYPE[kind] not in content_types:
        raise _invalid("This is not a valid .%s file" % kind, "invalid_file")


def inspect_upload(f) -> tuple[str, bytes]:
    """Validate an uploaded template (Django UploadedFile). Returns (kind, bytes)."""
    ext = os.path.splitext(f.name or "")[1].lower()
    kind = KINDS.get(ext)
    if kind is None:
        raise _invalid("Only .docx and .xlsx files are accepted (not %s)" % (ext or "files without an extension"), "invalid_file_type")
    if f.size > MAX_BYTES:
        raise _invalid("The file is larger than 10 MB", "file_too_large")
    f.seek(0)
    data = f.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise _invalid("The file is larger than 10 MB", "file_too_large")
    check_zip(data, kind)
    return kind, data
