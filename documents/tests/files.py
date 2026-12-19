"""Builders for the Word/Excel/zip files the tests feed to the module."""

import io
import zipfile

from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image


def docx_bytes(paragraphs=(), header=None, footer=None, split=False):
    """A .docx with these paragraphs. `split=True` writes every paragraph as one run per
    few characters with alternating bold, the way Word splits text while people type."""
    import docx

    d = docx.Document()
    for text in paragraphs:
        p = d.add_paragraph()
        if split:
            for i in range(0, len(text), 3):
                run = p.add_run(text[i : i + 3])
                run.bold = (i // 3) % 2 == 0
        else:
            p.add_run(text)
    if header is not None:
        d.sections[0].header.paragraphs[0].text = header
    if footer is not None:
        d.sections[0].footer.paragraphs[0].text = footer
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def xlsx_bytes(sheets):
    """sheets = {"Sheet name": {"A1": value, ...}}"""
    import openpyxl

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for title, cells in sheets.items():
        ws = wb.create_sheet(title)
        for ref, value in cells.items():
            ws[ref] = value
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def png_bytes(color=(10, 40, 160, 255), size=(240, 90)):
    buf = io.BytesIO()
    Image.new("RGBA", size, color).save(buf, "PNG")
    return buf.getvalue()


def zip_bytes(members: dict, compress=True):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


def upload(data: bytes, name: str):
    return SimpleUploadedFile(name, data, content_type="application/octet-stream")


def docx_text(data: bytes) -> str:
    """All text of a .docx: body (tables included), headers and footers; line breaks as \\n."""
    import docx

    d = docx.Document(io.BytesIO(data))
    out = [p.text for p in d.paragraphs]
    for table in d.tables:
        for row in table.rows:
            out.extend(cell.text for cell in row.cells)
    for section in d.sections:
        out.extend(p.text for p in section.header.paragraphs)
        out.extend(p.text for p in section.footer.paragraphs)
    return "\n".join(out)


def docx_with_footnote(body_paragraphs, footnote_text, sections=2):
    """A .docx with `sections` sections and a footnotes part that holds `footnote_text`."""
    import docx
    from docx.enum.section import WD_SECTION

    d = docx.Document()
    for i, text in enumerate(body_paragraphs):
        d.add_paragraph(text)
        if i < sections - 1:
            d.add_section(WD_SECTION.NEW_PAGE)
    while len(d.sections) < sections:
        d.add_section(WD_SECTION.NEW_PAGE)
    buf = io.BytesIO()
    d.save(buf)
    src = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    out = io.BytesIO()
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    footnotes = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:footnotes xmlns:w="{ns}">'
        f'<w:footnote w:id="1"><w:p><w:r><w:t>{footnote_text}</w:t></w:r></w:p></w:footnote></w:footnotes>'
    )
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "[Content_Types].xml":
                data = data.replace(
                    b"</Types>",
                    b'<Override PartName="/word/footnotes.xml" ContentType="application/vnd.openxmlformats-'
                    b'officedocument.wordprocessingml.footnotes+xml"/></Types>',
                )
            elif item.filename == "word/_rels/document.xml.rels":
                data = data.replace(
                    b"</Relationships>",
                    b'<Relationship Id="rIdFn1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                    b'relationships/footnotes" Target="footnotes.xml"/></Relationships>',
                )
            zf.writestr(item, data)
        zf.writestr("word/footnotes.xml", footnotes)
    return out.getvalue()
