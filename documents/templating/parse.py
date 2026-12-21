"""Read the placeholders of a template file: parse_template(data, kind) -> (fields, errors, warnings).

Word: text is read paragraph by paragraph (what a person sees), and the XML that
docxtpl hands to Jinja is checked a second time, so both views agree.
Excel: every text cell of every sheet.

errors   [{"code", "where", "message"}]   the template is refused when there is any
warnings [{"code", "where", "message"}]   it imports, but the manager should know
fields   [{"name", "type", "options", "label", "required", "help", "row_group", "row", "column", "order"}]
"""

from __future__ import annotations

import html
import io
import re
import zipfile

from lxml import etree

from .syntax import (
    MAX_FIELDS,
    ROW_RE,
    STATEMENT_MARKS,
    SYSTEM_NAMES,
    TAG,
    Tag,
    TagError,
    parse_tag,
    scan_text,
)

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
CORE_PROPERTIES = ("author", "comments", "identifier", "language", "subject", "title")
FOOTNOTES_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"


class Findings:
    """Collects tags (with the place they were found) and de-duplicated errors."""

    def __init__(self):
        self.tags: list[tuple[str, Tag]] = []
        self.errors: list[dict] = []
        self.warnings: list[dict] = []
        self._seen: set = set()

    def error(self, code: str, where: str, message: str) -> None:
        key = (code, where, message)
        if key not in self._seen:
            self._seen.add(key)
            self.errors.append({"code": code, "where": where, "message": f"{where}: {message}"})

    def warn(self, code: str, where: str, message: str) -> None:
        self.warnings.append({"code": code, "where": where, "message": f"{where}: {message}"})

    def add_text(self, where: str, text: str) -> None:
        tags, errors = scan_text(text)
        self.tags.extend((where, t) for t in tags)
        for code, message in errors:
            self.error(code, where, message)


# --- Word ------------------------------------------------------------------------------------------


def _paragraph_text(p) -> str:
    """The text of one paragraph. Tabs and line breaks are kept (they must not hide inside a
    placeholder); pictures become a marker character. Nested paragraphs (text boxes) are read on their own."""
    out: list[str] = []

    def walk(el):
        for child in el:
            tag = child.tag
            if tag == W + "p":
                continue
            if tag == W + "t":
                out.append(child.text or "")
            elif tag == W + "tab":
                out.append("\t")
            elif tag in (W + "br", W + "cr"):
                out.append("\n")
            elif tag in (W + "drawing", W + "pict", W + "object", W + "sym", W + "noBreakHyphen"):
                out.append("\ufffc")
            else:
                walk(child)

    walk(p)
    return "".join(out)


def _word_parts(tpl) -> list[tuple[str, str]]:
    """[(label, xml string)] for the body, headers, footers and footnotes: every part docxtpl renders."""
    parts = [("body", tpl.get_xml())]
    for uri, label in ((tpl.HEADER_URI, "header"), (tpl.FOOTER_URI, "footer")):
        for n, (_, part) in enumerate(tpl.get_headers_footers(uri), start=1):
            parts.append((label if n == 1 else f"{label} {n}", tpl.get_part_xml(part)))
    for section in tpl.docx.sections[:1]:
        for part in section.part.package.parts:
            if part.content_type == FOOTNOTES_CONTENT_TYPE:
                parts.append(("footnotes", tpl.get_part_xml(part)))
    return parts


def _scan_word(data: bytes, findings: Findings) -> None:
    from docxtpl import DocxTemplate

    try:
        tpl = DocxTemplate(io.BytesIO(data))
        tpl.init_docx()
        parts = _word_parts(tpl)
        props = {name: getattr(tpl.docx.core_properties, name) or "" for name in CORE_PROPERTIES}
    except Exception:  # noqa: BLE001 - whatever is wrong with the file, it is not a usable .docx
        findings.error("invalid_file", "file", "The file could not be read as a Word document")
        return

    for label, xml in parts:
        try:
            root = etree.fromstring(xml.encode("utf-8"), _PARSER)
        except etree.XMLSyntaxError:
            findings.error("invalid_file", label, "The XML of this part is broken")
            continue
        for p in root.iter(W + "p"):
            text = _paragraph_text(p)
            if "{" in text or "}" in text or "%" in text or "#" in text:
                findings.add_text(label, text)
        # What Jinja will really see after docxtpl merged the runs: must hold nothing we did not just accept.
        patched = DocxTemplate.patch_xml(tpl, xml)
        if any(mark in patched for mark in STATEMENT_MARKS):
            findings.error("statement_not_allowed", label, "Template code ({% %} or {# #}) is not allowed")
        for m in TAG.finditer(patched):
            try:
                parse_tag(html.unescape(m.group(1)))
            except TagError as exc:
                findings.error(exc.code, label, exc.message)
        leftover = TAG.sub("", patched)
        if "{{" in leftover or "}}" in leftover:
            findings.error("unclosed_tag", label, "A {{ or }} has no partner: close every placeholder on the same line")
    for name, value in props.items():
        if any(mark in value for mark in ("{{", "}}", *STATEMENT_MARKS)):
            findings.error("statement_not_allowed", "properties", f"Placeholders are not allowed in the document {name}")


# --- Excel -----------------------------------------------------------------------------------------


def _scan_excel(data: bytes, findings: Findings) -> None:
    import openpyxl

    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=False)
        sheets = wb.worksheets
        for ws in sheets:
            for row in ws.iter_rows():
                for cell in row:
                    value = getattr(cell, "value", None)
                    if isinstance(value, str) and cell.data_type == "s" and ("{" in value or "}" in value):
                        findings.add_text(f"{ws.title}!{cell.coordinate}", value)
        wb.close()
    except Exception:  # noqa: BLE001
        findings.error("invalid_file", "file", "The file could not be read as an Excel workbook")
        return
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for name in zf.namelist():
                if name.startswith("xl/drawings/") and name.endswith(".xml"):
                    if re.search(rb"<(?:\w+:)?sp[\s>]", zf.read(name)):
                        findings.warn(
                            "excel_shapes", "file", "Shapes and text boxes are lost when values are written (use cells)"
                        )
                        break
            if any(n.startswith("xl/charts/") for n in zf.namelist()):
                findings.warn("excel_charts", "file", "Charts are lost when values are written")
    except Exception:  # noqa: BLE001 - warnings are optional
        pass


# --- Fields ----------------------------------------------------------------------------------------


def build_fields(tags: list[tuple[str, Tag]], findings: Findings) -> list[dict]:
    """Turn the tags found into the field list (first appearance order), reporting conflicts."""
    specs: dict[str, dict] = {}  # name -> {"type", "options"|None when only written bare}
    order: list[str] = []
    derived_candidates: set[str] = set()
    for where, tag in tags:
        name = tag.name
        if name in SYSTEM_NAMES:
            if tag.type is not None:
                findings.error("reserved_name", where, f"'{name}' is filled in by the system: write {{{{ {name} }}}} without a type")
            continue
        if name.endswith("_text"):
            derived_candidates.add(name)
        spec = specs.get(name)
        if spec is None:
            specs[name] = {"type": tag.type, "options": list(tag.options), "where": where}
            order.append(name)
        elif tag.type is not None:
            if spec["type"] is None:
                spec.update(type=tag.type, options=list(tag.options))
            elif (spec["type"], spec["options"]) != (tag.type, list(tag.options)):
                findings.error(
                    "type_conflict", where, f"'{name}' is used with two different types ({spec['type']} and {tag.type})"
                )

    # <name>_text is the amount in words of a money/sum field, filled in by the system.
    for name in sorted(derived_candidates):
        base = specs.get(name[: -len("_text")])
        if base is not None and base["type"] in ("money", "sum"):
            if specs[name]["type"] is not None:
                findings.error("reserved_name", specs[name]["where"], f"'{name}' is the amount in words of '{name[:-5]}': write {{{{ {name} }}}} without a type")
            order.remove(name)
            del specs[name]

    if len(specs) > MAX_FIELDS:
        findings.error("too_many_fields", "file", f"More than {MAX_FIELDS} fields")

    fields = []
    for i, name in enumerate(order):
        spec = specs[name]
        fields.append(
            {
                "name": name,
                "type": spec["type"] or "text",
                "options": spec["options"] if spec["type"] else [],
                "label": name,
                "required": False,
                "help": "",
                "row_group": None,
                "row": None,
                "column": None,
                "order": i,
            }
        )

    for f in fields:
        if f["type"] == "sum":
            base = f["options"][0]
            numeric = [
                g for g in fields if g["type"] in ("number", "money") and (g["name"] == base or re.fullmatch(re.escape(base) + r"_\d+", g["name"]))
            ]
            if not numeric:
                findings.error("bad_sum", specs[f["name"]]["where"], f"sum({base}): there is no number or money field called '{base}' or '{base}_1', '{base}_2'...")
    _mark_rows(fields)
    return fields


def _mark_rows(fields: list[dict]) -> None:
    """item_1, amount_1, item_2, ... -> table rows. Columns that share the same row numbers form one table."""
    columns: dict[str, dict[int, dict]] = {}
    for f in fields:
        m = ROW_RE.match(f["name"])
        if m and f["type"] != "sum":
            columns.setdefault(m.group(1), {})[int(m.group(2))] = f
    tables: dict[frozenset, str] = {}
    for base, rows in columns.items():
        if len(rows) < 2:
            continue  # a single x_1 is just a field
        key = frozenset(rows)
        group = tables.setdefault(key, f"t{len(tables) + 1}")
        for index, f in rows.items():
            f["row_group"], f["row"], f["column"] = group, index, base


# --- Entry point ----------------------------------------------------------------------------------


def parse_template(data: bytes, kind: str) -> tuple[list[dict], list[dict], list[dict]]:
    findings = Findings()
    if kind == "docx":
        _scan_word(data, findings)
    elif kind == "xlsx":
        _scan_excel(data, findings)
    else:
        findings.error("invalid_file", "file", "Only .docx and .xlsx are supported")
    fields = build_fields(findings.tags, findings) if not any(e["code"] == "invalid_file" for e in findings.errors) else []
    if not findings.errors and not findings.tags:
        findings.error("no_fields", "file", "No placeholders found: write {{ name }} where a value goes")
    return fields, findings.errors, findings.warnings
