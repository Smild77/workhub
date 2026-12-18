"""
Local-mode static frontend server.

In production nginx serves frontend/ and does the "SSI" include of partials
(`<!--# include virtual="/partials/head.html" -->`). When running without nginx
(local / Windows), this view does the same job, with the same syntax.
"""

import mimetypes
import re
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse

INCLUDE_RE = re.compile(r'<!--#\s*include\s+virtual="(/[^"]+\.html)"\s*-->')
MAX_INCLUDE_DEPTH = 3

mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/json", ".json")
mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("image/svg+xml", ".svg")

_html_cache: dict[str, str] = {}  # only used when DEBUG is off


def _root() -> Path:
    return Path(settings.FRONTEND_DIR).resolve()


def _safe_file(rel: str) -> Path | None:
    """Return the real file for `rel` if it is inside FRONTEND_DIR, else None."""
    root = _root()
    if "\x00" in rel:
        return None
    try:
        target = (root / rel.lstrip("/")).resolve()
    except (OSError, ValueError):
        return None
    if root != target and root not in target.parents:
        return None
    return target if target.is_file() else None


def _render_html(file: Path, depth: int = 0) -> str:
    text = file.read_text(encoding="utf-8")
    if depth >= MAX_INCLUDE_DEPTH:
        return text

    def replace(match):
        part = _safe_file(match.group(1))
        return _render_html(part, depth + 1) if part else ""

    return INCLUDE_RE.sub(replace, text)


def _html_response(file: Path, status: int = 200) -> HttpResponse:
    key = str(file)
    if not settings.DEBUG and key in _html_cache:
        body = _html_cache[key]
    else:
        body = _render_html(file)
        if not settings.DEBUG:
            _html_cache[key] = body
    response = HttpResponse(body, status=status, content_type="text/html; charset=utf-8")
    response["Cache-Control"] = "no-cache"
    return response


def serve_frontend(request, path: str):
    rel = path or "index.html"
    if rel.endswith("/"):
        rel += "index.html"
    file = _safe_file(rel)
    if file is None:
        not_found = _safe_file("404.html")
        if not_found:
            return _html_response(not_found, status=404)
        raise Http404
    if file.suffix == ".html":
        return _html_response(file)
    content_type, _ = mimetypes.guess_type(file.name)
    response = FileResponse(open(file, "rb"), content_type=content_type or "application/octet-stream")
    response["Cache-Control"] = "max-age=3600"
    return response
