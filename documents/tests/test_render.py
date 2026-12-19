import io
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import docx
import openpyxl
from django.test import SimpleTestCase, override_settings

from documents import examples
from documents.templating.parse import parse_template
from documents.templating.render import RenderError, render

from .files import docx_bytes, docx_with_footnote, docx_text, png_bytes, xlsx_bytes

DOCX_CT = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX_CT = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def system(**extra):
    base = {
        "doc_number": "FN-6912-0007",
        "doc_date": date(2026, 12, 18),
        "title": "เบิกค่าอะไหล่",
        "requester": "สมชาย ใจดี",
        "department": "ฝ่ายผลิต",
        "today": date(2026, 12, 20),
        "requester_sign": None,
        "steps": {},
    }
    base.update(extra)
    return base


def picture_heights(xlsx: bytes) -> list[int]:
    """Height in pixels of every picture in the workbook, read from its drawing."""
    import re
    import zipfile

    with zipfile.ZipFile(io.BytesIO(xlsx)) as zf:
        xml = "".join(zf.read(n).decode() for n in zf.namelist() if n.startswith("xl/drawings/drawing"))
    return sorted(round(int(cy) / 9525) for cy in re.findall(r'<(?:xdr:)?ext [^>]*cy="(\d+)"', xml))


def template(data, kind):
    fields, errors, _ = parse_template(data, kind)
    assert not errors, errors
    return SimpleNamespace(kind=kind, fields=fields, read_source=lambda: data)


def render_word(paragraphs, values, sys=None, **kw):
    data = docx_bytes(paragraphs, **kw)
    out, name, ct = render(template(data, "docx"), values, sys or system())
    assert (name, ct) == ("FN-6912-0007.docx", DOCX_CT)
    return out


class RenderWordTests(SimpleTestCase):
    def test_values_are_never_evaluated_as_template_code_even_with_footnotes_in_many_sections(self):
        import zipfile

        data = docx_with_footnote(["a", "b", "c"], "ref {{ pay_to }}", sections=3)
        out, _, _ = render(template(data, "docx"), {"pay_to": "{{ 7*7 }} and {% if 1 %}"}, system(title="{{ 7*7 }}"))
        with zipfile.ZipFile(io.BytesIO(out)) as zf:
            xml = zf.read("word/footnotes.xml").decode()
        self.assertNotIn("49", xml)
        self.assertEqual(xml.replace("\u200b", "").count("{{ 7*7 }} and {% if 1 %}"), 1)

    def test_values_with_markup_are_text(self):
        out = render_word(["จ่ายให้ {{ pay_to }}"], {"pay_to": 'บริษัท A & B <script>alert("x")</script>'})
        self.assertIn('จ่ายให้ บริษัท A & B <script>alert("x")</script>', docx_text(out))
        docx.Document(io.BytesIO(out))  # opens

    def test_longtext_breaks_lines_and_text_does_not(self):
        out = render_word(["{{ memo:longtext }}|{{ one }}"], {"memo": "บรรทัด 1\nบรรทัด 2\r\nบรรทัด 3", "one": "a\nb"})
        self.assertEqual(docx.Document(io.BytesIO(out)).paragraphs[-1].text, "บรรทัด 1\nบรรทัด 2\nบรรทัด 3|a b")

    def test_control_characters_cannot_change_the_document(self):
        out = render_word(["{{ memo:longtext }}"], {"memo": "a\x07b\x0cc\x00d"})
        self.assertEqual(docx.Document(io.BytesIO(out)).paragraphs[-1].text, "abcd")

    def test_money_sum_and_words(self):
        paras = ["{{ amount_1:money }} {{ amount_2:money }} {{ amount_3:money }}", "{{ total:sum(amount) }} {{ total_text }} {{ amount_1_text }}", "{{ qty:number }} {{ big:number }}"]
        out = render_word(paras, {"amount_1": "1000", "amount_2": "250.5", "amount_3": "", "qty": "12.50", "big": "1250000"})
        text = docx_text(out)
        self.assertIn("1,000.00 250.50", text)
        self.assertIn("1,250.50 หนึ่งพันสองร้อยห้าสิบบาทห้าสิบสตางค์ หนึ่งพันบาทถ้วน", text)
        self.assertIn("12.5 1,250,000", text)  # a number shows the digits that were typed, no more

    def test_money_never_goes_through_float(self):
        out = render_word(["{{ a:money }} {{ b:money }} {{ t:sum(a) }} {{ a_1:money }}"], {"a": "0.1", "b": "0", "a_1": "0.2"})
        self.assertIn("0.10 0.00 0.30 0.20", docx_text(out))

    def test_dates_buddhist_and_common_era(self):
        paras = ["{{ d:date }} | {{ e:date(long) }} | {{ doc_date }} | {{ doc_date_long }} | {{ today }}"]
        values = {"d": "2026-12-18", "e": "2026-01-05"}
        self.assertIn("18 ธ.ค. 2569 | 5 มกราคม 2569 | 18 ธ.ค. 2569 | 18 ธันวาคม 2569 | 20 ธ.ค. 2569", docx_text(render_word(paras, values)))
        with override_settings(WORKHUB_DOC_YEAR="ce"):
            self.assertIn("18 ธ.ค. 2026 | 5 มกราคม 2026 | 18 ธ.ค. 2026 | 18 ธันวาคม 2026", docx_text(render_word(paras, values)))

    def test_check_select_text(self):
        paras = ["{{ a:check }}{{ b:check }} {{ way:select(เงินสด|เช็ค) }} [{{ blank }}]"]
        self.assertIn("☑☐ เช็ค [ ]".replace("[ ]", "[]"), docx_text(render_word(paras, {"a": True, "b": False, "way": "เช็ค"})))

    def test_system_fields_header_and_footer(self):
        out = render_word(
            ["{{ doc_number }} {{ title }} {{ requester }} {{ department }}", "{{ step1_name }} {{ step1_date }}"],
            {},
            system(steps={1: {"name": "ประเสริฐ", "date": date(2026, 12, 19), "sign": None}}),
            header="หัว {{ doc_number }}",
            footer="ท้าย {{ x }}",
        )
        text = docx_text(out)
        self.assertIn("FN-6912-0007 เบิกค่าอะไหล่ สมชาย ใจดี ฝ่ายผลิต", text)
        self.assertIn("ประเสริฐ 19 ธ.ค. 2569", text)
        self.assertIn("หัว FN-6912-0007", text)
        self.assertIn("ท้าย", text)
        self.assertNotIn("{{", text)

    def test_placeholder_split_by_bold_runs_keeps_the_text(self):
        out = render_word(["ก {{ pay_to:text }} ข {{ amount:money }} ค"], {"pay_to": "ร้านเอ", "amount": "5"}, split=True)
        self.assertIn("ร้านเอ", docx_text(out))
        self.assertIn("5.00", docx_text(out))
        self.assertNotIn("{{", docx_text(out))

    def test_signatures_are_pictures_and_missing_ones_are_blank(self):
        paras = ["[{{ requester_sign }}] [{{ step1_sign }}] [{{ step2_sign }}]"]
        sig = png_bytes()
        out = render_word(paras, {}, system(requester_sign=sig, steps={1: {"name": "x", "date": None, "sign": sig}}))
        d = docx.Document(io.BytesIO(out))
        self.assertEqual(len(d.inline_shapes), 2)
        self.assertEqual({round(s.height.cm, 1) for s in d.inline_shapes}, {1.2})
        self.assertEqual(d.paragraphs[-1].text.replace(" ", ""), "[][][]")
        out = render_word(paras, {}, system())
        self.assertEqual(len(docx.Document(io.BytesIO(out)).inline_shapes), 0)

    def test_same_signature_twice(self):
        out = render_word(["{{ requester_sign }}", "{{ requester_sign }}"], {}, system(requester_sign=png_bytes()))
        self.assertEqual(len(docx.Document(io.BytesIO(out)).inline_shapes), 2)

    def test_template_is_not_modified_and_each_render_is_fresh(self):
        data = docx_bytes(["{{ a }}"])
        t = SimpleNamespace(kind="docx", fields=parse_template(data, "docx")[0], read_source=lambda: data)
        first = render(t, {"a": "one"}, system())[0]
        second = render(t, {"a": "two"}, system())[0]
        self.assertIn("one", docx_text(first))
        self.assertIn("two", docx_text(second))
        self.assertNotIn("one", docx_text(second))
        self.assertIn("{{ a }}", docx_text(data))

    def test_bad_values_become_blank_and_unknown_values_are_ignored(self):
        out = render_word(["[{{ n:number }}] [{{ m:money }}] [{{ d:date }}] [{{ s:select(a|b) }}]"], {"n": "abc", "m": "-5", "d": "31/12/2026", "s": "zzz", "extra": "x"})
        self.assertIn("[] [] [] []", docx_text(out))

    def test_code_in_a_template_cannot_run(self):
        """Import refuses it; if one got in anyway the sandbox is the second line of defence."""
        data = docx_bytes(["{{ ''.__class__ }} {{ a }}"])
        t = SimpleNamespace(kind="docx", fields=[{"name": "a", "type": "text", "options": []}], read_source=lambda: data)
        with self.assertRaises(RenderError):
            render(t, {"a": "x"}, system())
        data = docx_bytes(["{{ a.__class__.__mro__ }}"])
        t = SimpleNamespace(kind="docx", fields=[{"name": "a", "type": "text", "options": []}], read_source=lambda: data)
        with self.assertRaises(RenderError):
            render(t, {"a": "x"}, system())

    def test_statements_cannot_run_either(self):
        for text in ("{% for i in range(3) %}x{% endfor %}", "{# c #}", "{%p if a %}"):
            data = docx_bytes([text])
            t = SimpleNamespace(kind="docx", fields=[], read_source=lambda data=data: data)
            with self.assertRaises(RenderError):
                render(t, {}, system())

    def test_expense_example_end_to_end(self):
        data = examples.build_expense_docx()
        t = template(data, "docx")
        sig = png_bytes()
        values = {
            "pay_to": "ร้านวัสดุ",
            "purpose": "ซื้ออะไหล่\nเร่งด่วน",
            "item_1": "ลูกปืน",
            "amount_1": "1200",
            "item_2": "สายพาน",
            "amount_2": "50.50",
            "pay_method": "เงินสด",
            "receipt_attached": True,
        }
        steps = {n: {"name": f"ผู้อนุมัติ {n}", "date": date(2026, 12, 18 + n), "sign": sig} for n in (1, 2, 3)}
        out, name, _ = render(t, values, system(requester_sign=sig, steps=steps))
        text = docx_text(out)
        for expected in ("FN-6912-0007", "18 ธันวาคม 2569", "สมชาย ใจดี", "ร้านวัสดุ", "ลูกปืน", "1,200.00", "50.50", "1,250.50", "หนึ่งพันสองร้อยห้าสิบบาทห้าสิบสตางค์", "เงินสด", "☑", "ผู้อนุมัติ 3", "21 ธ.ค. 2569", "บริษัท ตัวอย่าง จำกัด"):
            self.assertIn(expected, text)
        self.assertNotIn("{{", text)
        self.assertEqual(len(docx.Document(io.BytesIO(out)).inline_shapes), 4)


class RenderExcelTests(SimpleTestCase):
    def render(self, cells, values, sys=None, sheets=None):
        data = xlsx_bytes(sheets or {"Sheet1": cells})
        out, name, ct = render(template(data, "xlsx"), values, sys or system())
        self.assertEqual((name, ct), ("FN-6912-0007.xlsx", XLSX_CT))
        return openpyxl.load_workbook(io.BytesIO(out)), data

    def test_typed_values_numbers_stay_numbers(self):
        wb, _ = self.render(
            {"A1": "{{ qty:number }}", "B1": "{{ price:money }}", "C1": "=A1*B1", "D1": "{{ total:sum(price) }}", "E1": "{{ blank_n:number }}", "F1": "{{ name }}", "G1": "{{ d:date }}"},
            {"qty": "3", "price": "1250.50", "name": "ร้าน <A> & B", "d": "2026-12-18"},
        )
        ws = wb.active
        self.assertEqual((ws["A1"].value, ws["B1"].value, ws["D1"].value), (3, Decimal("1250.5"), Decimal("1250.5")))
        self.assertIsInstance(ws["A1"].value, (int, float))
        self.assertIsInstance(ws["B1"].value, (int, float))
        self.assertEqual(ws["B1"].number_format, "#,##0.00")
        self.assertEqual(ws["D1"].number_format, "#,##0.00")
        self.assertIsNone(ws["E1"].value)
        self.assertEqual(ws["F1"].value, "ร้าน <A> & B")
        self.assertEqual(ws["G1"].value, "18 ธ.ค. 2569")

    def test_template_formulas_survive_and_recalculate_on_open(self):
        wb, _ = self.render({"A1": "{{ qty:number }}", "B1": "{{ price:money }}", "C1": "=A1*B1", "C2": "=SUM(C1:C1)"}, {"qty": "2", "price": "10"})
        ws = wb.active
        self.assertEqual((ws["C1"].value, ws["C2"].value), ("=A1*B1", "=SUM(C1:C1)"))
        self.assertTrue(wb.calculation.fullCalcOnLoad)

    def test_text_that_looks_like_a_formula_stays_text(self):
        wb, _ = self.render({"A1": "{{ a }}", "B1": "x {{ a }}"}, {"a": "=1+1"})
        ws = wb.active
        self.assertEqual((ws["A1"].value, ws["A1"].data_type), ("=1+1", "s"))
        self.assertEqual((ws["B1"].value, ws["B1"].data_type), ("x =1+1", "s"))

    def test_mixed_text_and_longtext(self):
        wb, _ = self.render(
            {"A1": "ราคา {{ price:money }} บาท ({{ price_text }})", "A2": "{{ memo:longtext }}", "A3": "{{ doc_number }}", "A4": "[{{ requester_sign }}]"},
            {"price": "1250.5", "memo": "บรรทัด 1\nบรรทัด 2"},
        )
        ws = wb.active
        self.assertEqual(ws["A1"].value, "ราคา 1,250.50 บาท (หนึ่งพันสองร้อยห้าสิบบาทห้าสิบสตางค์)")
        self.assertEqual(ws["A2"].value, "บรรทัด 1\nบรรทัด 2")
        self.assertTrue(ws["A2"].alignment.wrap_text)
        self.assertEqual((ws["A3"].value, ws["A4"].value), ("FN-6912-0007", "[]"))

    def test_all_sheets(self):
        wb, _ = self.render(None, {"a": "1", "b": "2"}, sheets={"S1": {"A1": "{{ a }}"}, "S2": {"B2": "{{ b }}"}})
        self.assertEqual((wb["S1"]["A1"].value, wb["S2"]["B2"].value), ("1", "2"))

    def test_signature_pictures_anchored_at_their_cells(self):
        sig = png_bytes(size=(300, 100))
        data = xlsx_bytes({"S": {"B3": "{{ requester_sign }}", "D3": "{{ step1_sign }}", "F3": "{{ step2_sign }}"}})
        sysd = system(requester_sign=sig, steps={1: {"name": "x", "date": None, "sign": sig}})
        out = render(template(data, "xlsx"), {}, sysd)[0]
        ws = openpyxl.load_workbook(io.BytesIO(out))["S"]
        anchors = sorted((img.anchor._from.col, img.anchor._from.row) for img in ws._images)
        self.assertEqual(anchors, [(1, 2), (3, 2)])  # B3 and D3; nothing for the missing step2 signature
        self.assertEqual(picture_heights(out), [45, 45])
        self.assertEqual((ws["B3"].value, ws["D3"].value, ws["F3"].value), (None, None, None))

    def test_signature_fits_a_row_with_an_explicit_height(self):
        import openpyxl as ox

        wb = ox.Workbook()
        ws = wb.active
        ws["A1"] = "{{ requester_sign }}"
        ws.row_dimensions[1].height = 24  # points = 32 px
        buf = io.BytesIO()
        wb.save(buf)
        data = buf.getvalue()
        out = render(template(data, "xlsx"), {}, system(requester_sign=png_bytes()))[0]
        self.assertEqual(picture_heights(out), [30])  # 24 pt = 32 px, less 2 px

    def test_purchase_example_end_to_end(self):
        data = examples.build_purchase_xlsx()
        sig = png_bytes()
        values = {"vendor": "ร้านเอ บี", "need_by": "2026-12-25", "item_1": "สว่าน", "qty_1": "2", "price_1": "1500", "item_2": "ดอกสว่าน", "qty_2": "10", "price_2": "35.25"}
        steps = {n: {"name": f"คน {n}", "date": date(2026, 12, 18 + n), "sign": sig} for n in (1, 2, 3)}
        out = render(template(data, "xlsx"), values, system(requester_sign=sig, steps=steps))[0]
        ws = openpyxl.load_workbook(io.BytesIO(out)).active
        self.assertEqual((ws["B4"].value, ws["E4"].value, ws["B5"].value), ("FN-6912-0007", "18 ธ.ค. 2569", "สมชาย ใจดี"))
        self.assertEqual((ws["B6"].value, ws["E6"].value, ws["B9"].value), ("ร้านเอ บี", "25 ธ.ค. 2569", "สว่าน"))
        self.assertEqual((ws["C9"].value, ws["D9"].value, ws["E9"].value), (2, Decimal("1500"), '=IF(OR(C9="",D9=""),"",C9*D9)'))
        self.assertEqual((ws["D10"].value, ws["E17"].value), (Decimal("35.25"), "=SUM(E9:E16)"))
        self.assertEqual(ws["C21"].value, "( คน 1 )")
        self.assertEqual(len(ws._images), 4)
        self.assertEqual(ws.merged_cells.ranges and len(ws.merged_cells.ranges), 3)
