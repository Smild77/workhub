"""Example templates, built with code so the people who write templates can see how.

    python -c "import documents.examples as e; e.write_all('frontend/assets/examples')"

The company and the documents are made up ("บริษัท ตัวอย่าง จำกัด"). Nothing here
touches Django or the database.
"""

from __future__ import annotations

import io
import os

COMPANY = "บริษัท ตัวอย่าง จำกัด"
FONT = "TH Sarabun New"
EXPENSE_FILENAME = "ใบขอเบิกเงิน-ตัวอย่าง.docx"
PURCHASE_FILENAME = "ใบขออนุมัติซื้อ-ตัวอย่าง.xlsx"


# --- Word ------------------------------------------------------------------------------------------


def _setup_word(doc, size=16):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    style = doc.styles["Normal"]
    style.font.name = FONT
    style.font.size = Pt(size)
    rpr = style.element.get_or_add_rPr()
    fonts = rpr.get_or_add_rFonts()
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        fonts.set(qn(attr), FONT)
    size_cs = OxmlElement("w:szCs")
    size_cs.set(qn("w:val"), str(size * 2))
    rpr.append(size_cs)
    style.paragraph_format.space_after = Pt(2)
    for section in doc.sections:
        section.left_margin = section.right_margin = Cm(2)
        section.top_margin = Cm(1.8)
        section.bottom_margin = Cm(1.5)


def _para(container, text="", bold=False, size=None, align=None):
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    p = container.add_paragraph() if hasattr(container, "add_paragraph") else container
    run = p.add_run(text)
    run.bold = bold
    if size:
        run.font.size = Pt(size)
    if align == "center":
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    elif align == "right":
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    return p


def _cell(cell, text, bold=False, align=None, size=None):
    cell.text = ""
    _para(cell.paragraphs[0], text, bold=bold, align=align, size=size)


def build_expense_docx() -> bytes:
    """ใบขอเบิกเงิน: header, fields, a 5-row item table with a sum, a tick box and 4 signatures."""
    from docx import Document
    from docx.shared import Cm

    doc = Document()
    _setup_word(doc)
    section = doc.sections[0]
    head = section.header.paragraphs[0]
    _para(head, COMPANY, bold=True, size=20, align="center")
    _para(section.header, "(บริษัทสมมติ ใช้เป็นตัวอย่างเท่านั้น)", size=12, align="center")
    section.footer.paragraphs[0].text = ""
    _para(section.footer.paragraphs[0], "แบบฟอร์ม FN-01 · พิมพ์จากระบบ WorkHub", size=12, align="center")

    _para(doc, "ใบขอเบิกเงิน", bold=True, size=24, align="center")
    info = doc.add_table(rows=1, cols=2)
    _cell(info.rows[0].cells[0], "เลขที่ {{ doc_number }}")
    _cell(info.rows[0].cells[1], "วันที่ {{ doc_date_long }}", align="right")
    _para(doc, "ผู้ขอเบิก {{ requester }}      แผนก {{ department }}")
    _para(doc, "จ่ายให้ {{ pay_to }}")
    _para(doc, "เพื่อ {{ purpose:longtext }}")

    table = doc.add_table(rows=1, cols=3)
    table.style = "Table Grid"
    for cell, text in zip(table.rows[0].cells, ("ลำดับ", "รายการ", "จำนวนเงิน (บาท)")):
        _cell(cell, text, bold=True, align="center")
    for n in range(1, 6):
        row = table.add_row().cells
        _cell(row[0], str(n), align="center")
        _cell(row[1], "{{ item_%d }}" % n)
        _cell(row[2], "{{ amount_%d:money }}" % n, align="right")
    row = table.add_row().cells
    _cell(row[0], "")
    _cell(row[1], "รวมเงิน", bold=True, align="right")
    _cell(row[2], "{{ total:sum(amount) }}", bold=True, align="right")
    for row in table.rows:
        row.cells[0].width, row.cells[1].width, row.cells[2].width = Cm(1.8), Cm(11), Cm(4.2)

    _para(doc, "(ตัวอักษร) {{ total_text }}")
    _para(doc, "วิธีจ่ายเงิน {{ pay_method:select(เงินสด|โอนเข้าบัญชี|เช็ค) }}")
    _para(doc, "{{ receipt_attached:check }} แนบใบเสร็จรับเงิน")
    _para(doc, "")

    signs = doc.add_table(rows=4, cols=4)
    titles = ("ผู้ขอเบิก", "หัวหน้างาน", "ฝ่ายบัญชี", "ผู้จัดการ")
    keys = ("requester", "step1", "step2", "step3")
    for col, (title, key) in enumerate(zip(titles, keys)):
        cells = [signs.rows[r].cells[col] for r in range(4)]
        _cell(cells[0], title, bold=True, align="center")
        _cell(cells[1], "{{ %s_sign }}" % key, align="center")
        _cell(cells[2], "( {{ %s }} )" % ("requester" if key == "requester" else key + "_name"), align="center")
        _cell(cells[3], "{{ %s }}" % ("doc_date" if key == "requester" else key + "_date"), align="center")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def build_memo_docx() -> bytes:
    """A short memo without a review route (used by the demo data, not shipped as a download)."""
    from docx import Document

    doc = Document()
    _setup_word(doc)
    _para(doc.sections[0].header.paragraphs[0], COMPANY, bold=True, size=20, align="center")
    _para(doc, "บันทึกข้อความ", bold=True, size=24, align="center")
    _para(doc, "เลขที่ {{ doc_number }}      วันที่ {{ doc_date_long }}")
    _para(doc, "จาก {{ requester }} ({{ department }})")
    _para(doc, "ถึง {{ to_whom }}")
    _para(doc, "เรื่อง {{ title }}")
    _para(doc, "{{ body:longtext }}")
    _para(doc, "")
    _para(doc, "{{ requester_sign }}", align="center")
    _para(doc, "( {{ requester }} )", align="center")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# --- Excel -----------------------------------------------------------------------------------------


def build_purchase_xlsx() -> bytes:
    """ใบขออนุมัติซื้อ: 8 item rows, a formula column, SUM, a date and 4 signature cells."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, Side

    wb = Workbook()
    ws = wb.active
    ws.title = "ใบขออนุมัติซื้อ"
    base = Font(name=FONT, size=14)
    bold = Font(name=FONT, size=14, bold=True)
    thin = Side(style="thin")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for col, width in zip("ABCDE", (8, 38, 12, 16, 18)):
        ws.column_dimensions[col].width = width

    def put(ref, value, font=base, align=None, border=None, fmt=None):
        cell = ws[ref]
        cell.value = value
        cell.font = font
        if align:
            cell.alignment = align
        if border:
            cell.border = border
        if fmt:
            cell.number_format = fmt
        return cell

    ws.merge_cells("A1:E1")
    put("A1", COMPANY, Font(name=FONT, size=18, bold=True), center)
    ws.merge_cells("A2:E2")
    put("A2", "ใบขออนุมัติซื้อ", Font(name=FONT, size=20, bold=True), center)
    put("A4", "เลขที่")
    put("B4", "{{ doc_number }}")
    put("D4", "วันที่")
    put("E4", "{{ doc_date }}")
    put("A5", "ผู้ขอ")
    put("B5", "{{ requester }}")
    put("D5", "แผนก")
    put("E5", "{{ department }}")
    put("A6", "ผู้ขาย")
    put("B6", "{{ vendor }}")
    put("D6", "ต้องการภายใน")
    put("E6", "{{ need_by:date }}")

    for col, text in zip("ABCDE", ("ลำดับ", "รายการ", "จำนวน", "ราคา/หน่วย", "รวม")):
        put(f"{col}8", text, bold, center, box)
    for n in range(1, 9):
        r = 8 + n
        put(f"A{r}", n, base, center, box)
        put(f"B{r}", "{{ item_%d }}" % n, base, None, box)
        put(f"C{r}", "{{ qty_%d:number }}" % n, base, Alignment(horizontal="right"), box)
        put(f"D{r}", "{{ price_%d:money }}" % n, base, Alignment(horizontal="right"), box, "#,##0.00")
        put(f"E{r}", f'=IF(OR(C{r}="",D{r}=""),"",C{r}*D{r})', base, Alignment(horizontal="right"), box, "#,##0.00")
    ws.merge_cells("A17:D17")
    put("A17", "รวมทั้งสิ้น (บาท)", bold, Alignment(horizontal="right"), box)
    put("E17", "=SUM(E9:E16)", bold, Alignment(horizontal="right"), box, "#,##0.00")

    for col, title in zip("BCDE", ("ผู้ขอ", "หัวหน้างาน", "ฝ่ายบัญชี", "ผู้จัดการ")):
        put(f"{col}19", title, bold, center)
    for col, key in zip("BCDE", ("requester", "step1", "step2", "step3")):
        put(f"{col}20", "{{ %s_sign }}" % key, base, center)
        put(f"{col}21", "( {{ %s }} )" % ("requester" if key == "requester" else key + "_name"), base, center)
        put(f"{col}22", "{{ %s }}" % ("doc_date" if key == "requester" else key + "_date"), base, center)
    ws.row_dimensions[20].height = 40  # room for a signature picture (1.2 cm)
    ws.page_setup.orientation = "portrait"
    ws.page_setup.fitToWidth = 1
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToHeight = 0
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def write_all(directory: str) -> list[str]:
    """Write the two downloadable examples; returns their paths."""
    os.makedirs(directory, exist_ok=True)
    paths = []
    for name, data in ((EXPENSE_FILENAME, build_expense_docx()), (PURCHASE_FILENAME, build_purchase_xlsx())):
        path = os.path.join(directory, name)
        with open(path, "wb") as fh:
            fh.write(data)
        paths.append(path)
    return paths
