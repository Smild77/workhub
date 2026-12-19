"""Write a form's values into the original Word / Excel template.

    render(template, values, system) -> (file bytes, file name, content type)

`template` needs .kind ("docx" | "xlsx"), .fields and .read_source() (bytes).
`values` are the form values (checked again here: bad ones become blank).
`system` is what the services collect (see values.resolve). The source file is
never modified; every call renders a fresh copy.
"""

from __future__ import annotations

import io
import logging
import re

import jinja2
from jinja2.sandbox import SandboxedEnvironment

from .parse import FOOTNOTES_CONTENT_TYPE
from .syntax import STATEMENT_MARKS, TAG
from .values import Resolved, clean_data, resolve

log = logging.getLogger(__name__)

CONTENT_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
SIGN_HEIGHT_CM = 1.2
SIGN_HEIGHT_PX = 45  # 1.2 cm at 96 dpi
SINGLE_TAG = re.compile(r"^\{\{([^{}]*)\}\}$")


_OPENERS = re.compile(r"\{(?=[{%#])")


def neutralise(text: str) -> str:
    """Break up '{{', '{%' and '{#' (zero-width space between the two characters) so a
    value can never be read as template code, whatever renders it later."""
    return _OPENERS.sub("{\u200b", text)


class RenderError(Exception):
    """The template could not be filled (broken file, or code the sandbox refused)."""


def _tag_name(inner: str) -> str:
    return inner.strip().split(":", 1)[0].strip()


# --- Word --------------------------------------------------------------------------------------------


def _word_class():
    from docxtpl import DocxTemplate

    class WorkHubDocx(DocxTemplate):
        def patch_xml(self, src):
            src = super().patch_xml(src)  # merges the runs Word split inside {{ }}
            if any(mark in src for mark in STATEMENT_MARKS):  # import refuses these; never run one
                raise RenderError("The template contains code, which is not allowed")
            return TAG.sub(lambda m: "{{ " + _tag_name(m.group(1)) + " }}", src)  # drop ":type"

        def render_footnotes(self, context, jinja_env=None):
            # docxtpl loops over every section and then over all package parts, so a
            # document with N sections renders footnotes.xml N times; the 2nd pass would
            # treat already filled-in values as template code. Render each part once.
            from docxtpl import DocxTemplate

            seen: set = set()
            parts = []
            for section in self.docx.sections:
                for part in section.part.package.parts:
                    if part.partname not in seen:
                        seen.add(part.partname)
                        parts.append(part)
            if jinja_env is None:
                jinja_env = jinja2.Environment()
            for part in parts:
                if part.content_type == FOOTNOTES_CONTENT_TYPE:
                    blob = part.blob.decode("utf-8") if isinstance(part.blob, bytes) else part.blob
                    xml = DocxTemplate.render_xml_part(self, self.patch_xml(blob), part, context, jinja_env)
                    part._blob = xml.encode("utf-8")

    return WorkHubDocx


def render_word(source: bytes, resolved: Resolved) -> bytes:
    from docx.shared import Cm
    from docxtpl import InlineImage

    try:
        tpl = _word_class()(io.BytesIO(source))
        context: dict = dict(resolved.display)
        for name, png in resolved.signs.items():
            context[name] = InlineImage(tpl, io.BytesIO(png), height=Cm(SIGN_HEIGHT_CM)) if png else ""
        # Values hold user text ('<', '&'), and a template may carry code we did not
        # expect: autoescape on, sandbox on (import already refuses anything but {{ name }}).
        # StrictUndefined: what the sandbox refuses (like ''.__class__) raises instead of printing nothing.
        tpl.render(context, jinja_env=SandboxedEnvironment(autoescape=True, undefined=jinja2.StrictUndefined))
        out = io.BytesIO()
        tpl.save(out)
        return out.getvalue()
    except RenderError:
        raise
    except jinja2.TemplateError as exc:
        raise RenderError(f"The template could not be filled: {exc}") from exc
    except Exception as exc:  # noqa: BLE001 - a broken file must not become a 500 page with details
        log.warning("Word render failed: %r", exc)
        raise RenderError("The template could not be filled") from exc


# --- Excel -------------------------------------------------------------------------------------------


def _force_text(cell, text: str) -> None:
    """Store `text` as a string even when it starts with '=' (so a typed value can never become a formula)."""
    cell.value = text
    cell.data_type = "s"


def _add_signature(ws, cell, png: bytes) -> None:
    from openpyxl.drawing.image import Image

    img = Image(io.BytesIO(png))
    target = SIGN_HEIGHT_PX
    row_height = ws.row_dimensions[cell.row].height  # points, None = default
    if row_height:
        target = max(8, min(target, int(row_height * 96 / 72) - 2))
    ratio = img.width / img.height if img.height else 1
    img.height, img.width = target, max(1, int(target * ratio))
    ws.add_image(img, cell.coordinate)


def render_excel(source: bytes, resolved: Resolved) -> bytes:
    import openpyxl
    from copy import copy

    try:
        wb = openpyxl.load_workbook(io.BytesIO(source))
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                for cell in row:
                    value = cell.value
                    if cell.data_type != "s" or not isinstance(value, str) or "{{" not in value:
                        continue
                    single = SINGLE_TAG.match(value.strip())
                    name = _tag_name(single.group(1)) if single else None
                    if name in resolved.signs:
                        png = resolved.signs[name]
                        cell.value = None
                        if png:
                            _add_signature(ws, cell, png)
                    elif name in resolved.numbers:
                        # A number stays a number: the template's own formulas (=C5*D5, =SUM(...)) use it.
                        cell.value = resolved.numbers[name]
                        if name in resolved.formats:
                            cell.number_format = resolved.formats[name]
                    elif single:
                        _force_text(cell, resolved.display.get(name, ""))
                        if name in resolved.multiline:
                            align = copy(cell.alignment)
                            align.wrap_text = True
                            cell.alignment = align
                    else:
                        _force_text(cell, TAG.sub(lambda m: resolved.display.get(_tag_name(m.group(1)), ""), value))
        wb.calculation.fullCalcOnLoad = True  # formulas in the template recalculate when opened
        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()
    except Exception as exc:  # noqa: BLE001
        log.warning("Excel render failed: %r", exc)
        raise RenderError("The template could not be filled") from exc


# --- Entry point -------------------------------------------------------------------------------------


def render(template, values: dict, system: dict) -> tuple[bytes, str, str]:
    clean, _ = clean_data(template.fields, values, enforce_required=False)
    resolved = resolve(template.fields, clean, system)
    resolved.display = {k: neutralise(v) if isinstance(v, str) else v for k, v in resolved.display.items()}
    source = template.read_source()
    data = render_word(source, resolved) if template.kind == "docx" else render_excel(source, resolved)
    filename = f"{system.get('doc_number') or 'document'}.{template.kind}"
    return data, filename, CONTENT_TYPES[template.kind]
