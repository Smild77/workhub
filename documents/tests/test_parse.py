import io
import zipfile

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from documents import examples
from documents.templating import upload
from documents.templating.parse import parse_template

from .files import docx_bytes, upload as make_upload, xlsx_bytes, zip_bytes


def parse(data, kind="docx"):
    return parse_template(data, kind)


def codes(errors):
    return [e["code"] for e in errors]


class ParseWordTests(SimpleTestCase):
    def test_fields_types_and_order(self):
        data = docx_bytes(
            [
                "ผู้รับ {{ payee }} หมายเหตุ {{ memo:longtext }}",
                "{{ amount:money }} {{ qty:number }} {{ when:date }} {{ when_long:date(long) }}",
                "{{ way:select(เงินสด|โอน|เช็ค) }} {{ ok:check }} {{ total:sum(amount) }} {{ payee }}",
            ]
        )
        fields, errors, warnings = parse(data)
        self.assertEqual((errors, warnings), ([], []))
        self.assertEqual(
            [(f["name"], f["type"], f["options"]) for f in fields],
            [
                ("payee", "text", []),
                ("memo", "longtext", []),
                ("amount", "money", []),
                ("qty", "number", []),
                ("when", "date", []),
                ("when_long", "date", ["long"]),
                ("way", "select", ["เงินสด", "โอน", "เช็ค"]),
                ("ok", "check", []),
                ("total", "sum", ["amount"]),
            ],
        )
        self.assertEqual([f["order"] for f in fields], list(range(9)))
        self.assertTrue(all(f["label"] == f["name"] and f["required"] is False and f["help"] == "" for f in fields))

    def test_whitespace_inside_braces_is_free(self):
        fields, errors, _ = parse(docx_bytes(["{{a}} {{  b : money  }}"]))
        self.assertEqual(errors, [])
        self.assertEqual([(f["name"], f["type"]) for f in fields], [("a", "text"), ("b", "money")])

    def test_placeholder_split_across_runs(self):
        data = docx_bytes(["ก {{ pay_to:text }} ข {{ amount:money }} ค"], split=True)
        fields, errors, _ = parse(data)
        self.assertEqual(errors, [])
        self.assertEqual([f["name"] for f in fields], ["pay_to", "amount"])

    def test_header_and_footer_are_read(self):
        data = docx_bytes(["{{ body_field }}"], header="หัว {{ head_field }}", footer="ท้าย {{ foot_field:money }}")
        fields, errors, _ = parse(data)
        self.assertEqual(errors, [])
        self.assertEqual({f["name"] for f in fields}, {"body_field", "head_field", "foot_field"})
        _, errors, _ = parse(docx_bytes(["{{ ok }}"], header="{{ Bad }}"))
        self.assertEqual((codes(errors), errors[0]["where"]), (["bad_name"], "header"))
        _, errors, _ = parse(docx_bytes(["{{ ok }}"], footer="{% if x %}"))
        self.assertEqual((codes(errors), errors[0]["where"]), (["statement_not_allowed"], "footer"))

    def test_table_rows_are_grouped(self):
        paras = [f"{{{{ item_{n} }}}} {{{{ amount_{n}:money }}}}" for n in (1, 2, 3)] + ["{{ lonely_1 }} {{ note_2 }}"]
        fields, errors, _ = parse(docx_bytes(paras))
        self.assertEqual(errors, [])
        by = {f["name"]: f for f in fields}
        self.assertEqual((by["item_2"]["row_group"], by["item_2"]["row"], by["item_2"]["column"]), ("t1", 2, "item"))
        self.assertEqual(by["amount_3"]["row_group"], "t1")
        self.assertIsNone(by["lonely_1"]["row_group"])  # a single x_1 is just a field
        self.assertIsNone(by["note_2"]["row_group"])

    def test_system_fields_are_not_fields(self):
        data = docx_bytes(["{{ doc_number }} {{ doc_date }} {{ requester_sign }} {{ step2_name }} {{ x:money }} {{ x_text }}"])
        fields, errors, _ = parse(data)
        self.assertEqual(errors, [])
        self.assertEqual([f["name"] for f in fields], ["x"])  # x_text = amount in words of x

    def test_text_suffix_is_a_normal_field_when_base_is_not_money(self):
        fields, errors, _ = parse(docx_bytes(["{{ memo_text }} {{ memo:longtext }}"]))
        self.assertEqual(errors, [])
        self.assertEqual({f["name"] for f in fields}, {"memo", "memo_text"})

    def test_bare_name_after_typed_use_is_fine(self):
        fields, errors, _ = parse(docx_bytes(["{{ amount:money }} ... {{ amount }}"]))
        self.assertEqual(errors, [])
        self.assertEqual([(f["name"], f["type"]) for f in fields], [("amount", "money")])

    def test_error_codes(self):
        cases = {
            "bad_tag": ["{{ ''.__class__ }}", "{{ }}", "{{ a b }}", "{{ x.y }}", "{{ 1 + 1 }}", "{{r a }}", "{{ a|upper }}", "{{{ a }}}"],
            "bad_name": ["{{ Name }}", "{{ a" + "b" * 40 + " }}", "{{ _x }}"],
            "unknown_type": ["{{ a:wat }}", "{{ a:Money }}", "{{ a:select() }}", "{{ a:select(x|x) }}", "{{ a:date(short) }}", "{{ a:sum(Bad) }}"],
            "unclosed_tag": ["{{ a", "a }}", "{{ a }} {{ b"],
            "reserved_name": ["{{ doc_number:text }}", "{{ step1_sign:money }}", "{{ requester:text }}"],
            "statement_not_allowed": ["{% if x %}", "x %}", "{# note #}", "{%p for a in b %}"],
        }
        for code, samples in cases.items():
            for sample in samples:
                with self.subTest(code=code, sample=sample):
                    _, errors, _ = parse(docx_bytes(["{{ fine }}", sample]))
                    self.assertIn(code, codes(errors), errors)
                    self.assertTrue(all(e["where"] == "body" and e["message"].startswith("body:") for e in errors))

    def test_type_conflict(self):
        _, errors, _ = parse(docx_bytes(["{{ a:money }} {{ a:text }}"]))
        self.assertEqual(codes(errors), ["type_conflict"])
        _, errors, _ = parse(docx_bytes(["{{ a:select(x|y) }} {{ a:select(x|z) }}"]))
        self.assertEqual(codes(errors), ["type_conflict"])
        _, errors, _ = parse(docx_bytes(["{{ a:date }} {{ a:date(long) }}"]))
        self.assertEqual(codes(errors), ["type_conflict"])

    def test_reserved_derived_name(self):
        _, errors, _ = parse(docx_bytes(["{{ x:money }} {{ x_text:text }}"]))
        self.assertEqual(codes(errors), ["reserved_name"])

    def test_no_fields(self):
        _, errors, _ = parse(docx_bytes(["just text", "{ single braces }"]))
        self.assertEqual(codes(errors), ["no_fields"])

    def test_only_system_fields_is_allowed(self):
        fields, errors, _ = parse(docx_bytes(["{{ title }} {{ requester }}"]))
        self.assertEqual((fields, errors), ([], []))

    def test_too_many_fields(self):
        paras = [" ".join("{{ f%d }}" % i for i in range(start, start + 50)) for start in range(0, 201, 50)]
        _, errors, _ = parse(docx_bytes(paras))
        self.assertEqual(codes(errors), ["too_many_fields"])

    def test_bad_sum(self):
        _, errors, _ = parse(docx_bytes(["{{ t:sum(amount) }} {{ other:money }}"]))
        self.assertEqual(codes(errors), ["bad_sum"])
        _, errors, _ = parse(docx_bytes(["{{ t:sum(amount) }} {{ amount_1:number }} {{ amount_2:number }}"]))
        self.assertEqual(errors, [])
        _, errors, _ = parse(docx_bytes(["{{ t:sum(amount) }} {{ amount_1:text }}"]))
        self.assertEqual(codes(errors), ["bad_sum"])

    def test_core_properties_must_not_carry_code(self):
        import docx

        d = docx.Document()
        d.add_paragraph("{{ a }}")
        d.core_properties.title = "{{ ''.__class__ }}"
        buf = io.BytesIO()
        d.save(buf)
        _, errors, _ = parse(buf.getvalue())
        self.assertEqual((codes(errors), errors[0]["where"]), (["statement_not_allowed"], "properties"))

    def test_garbage_is_reported_not_raised(self):
        _, errors, _ = parse(b"not a zip", "docx")
        self.assertEqual(codes(errors), ["invalid_file"])
        _, errors, _ = parse(zip_bytes({"hello.txt": "x"}), "docx")
        self.assertEqual(codes(errors), ["invalid_file"])

    def test_examples_are_valid(self):
        fields, errors, warnings = parse(examples.build_expense_docx())
        self.assertEqual((errors, warnings), ([], []))
        names = {f["name"] for f in fields}
        self.assertTrue({"pay_to", "purpose", "item_5", "amount_5", "total", "pay_method", "receipt_attached"} <= names)
        self.assertNotIn("total_text", names)
        types = {f["name"]: f["type"] for f in fields}
        self.assertEqual((types["purpose"], types["total"], types["pay_method"]), ("longtext", "sum", "select"))
        fields, errors, warnings = parse(examples.build_memo_docx())
        self.assertEqual(errors, [])


class ParseExcelTests(SimpleTestCase):
    def test_every_sheet_every_cell(self):
        data = xlsx_bytes(
            {
                "แรก": {"A1": "{{ a }}", "B7": "ราคา {{ price:money }}", "C3": 12, "D1": "=SUM(A1:A2)"},
                "สอง": {"A1": "{{ b:number }}", "Z99": "{{ c:date }}"},
            }
        )
        fields, errors, warnings = parse(data, "xlsx")
        self.assertEqual((errors, warnings), ([], []))
        self.assertEqual([(f["name"], f["type"]) for f in fields], [("a", "text"), ("price", "money"), ("b", "number"), ("c", "date")])

    def test_errors_carry_sheet_and_cell(self):
        data = xlsx_bytes({"ok": {"A1": "{{ a }}"}, "ชีต 2": {"B5": "{{ Bad }}", "C6": "{% x %}"}})
        _, errors, _ = parse(data, "xlsx")
        self.assertEqual(sorted((e["code"], e["where"]) for e in errors), [("bad_name", "ชีต 2!B5"), ("statement_not_allowed", "ชีต 2!C6")])
        self.assertTrue(errors[0]["message"].startswith(errors[0]["where"] + ":"))

    def test_formulas_are_not_scanned_and_no_fields(self):
        _, errors, _ = parse(xlsx_bytes({"s": {"A1": "=1+1", "B1": "plain"}}), "xlsx")
        self.assertEqual(codes(errors), ["no_fields"])

    def test_shapes_warn(self):
        data = xlsx_bytes({"s": {"A1": "{{ a }}"}})
        zin = zipfile.ZipFile(io.BytesIO(data))
        members = {n: zin.read(n) for n in zin.namelist()}
        members["xl/drawings/drawing1.xml"] = (
            b'<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing">'
            b"<xdr:twoCellAnchor><xdr:sp><xdr:txBody/></xdr:sp></xdr:twoCellAnchor></xdr:wsDr>"
        )
        _, errors, warnings = parse(zip_bytes(members), "xlsx")
        self.assertEqual(errors, [])
        self.assertEqual([w["code"] for w in warnings], ["excel_shapes"])

    def test_example_is_valid(self):
        fields, errors, warnings = parse(examples.build_purchase_xlsx(), "xlsx")
        self.assertEqual((errors, warnings), ([], []))
        names = {f["name"] for f in fields}
        self.assertTrue({"vendor", "need_by", "item_8", "qty_8", "price_8"} <= names)
        self.assertEqual(len(fields), 2 + 8 * 3)

    def test_garbage(self):
        _, errors, _ = parse(zip_bytes({"x": "y"}), "xlsx")
        self.assertEqual(codes(errors), ["invalid_file"])


class UploadChecksTests(SimpleTestCase):
    def check(self, data, name):
        with self.assertRaises(ValidationError) as ctx:
            upload.inspect_upload(make_upload(data, name))
        e = ctx.exception.error_list[0]
        self.assertEqual(e.params["field"], "file")
        return e.code

    def test_accepts_real_files(self):
        self.assertEqual(upload.inspect_upload(make_upload(examples.build_expense_docx(), "a.docx"))[0], "docx")
        self.assertEqual(upload.inspect_upload(make_upload(examples.build_purchase_xlsx(), "A.XLSX"))[0], "xlsx")

    def test_other_extensions_are_refused(self):
        data = examples.build_expense_docx()
        for name in ("a.docm", "a.xlsm", "a.doc", "a.xls", "a.pdf", "a.zip", "a", "a.docx.exe"):
            with self.subTest(name=name):
                self.assertEqual(self.check(data, name), "invalid_file_type")

    def test_not_a_zip(self):
        self.assertEqual(self.check(b"%PDF-1.4 nope", "a.docx"), "invalid_file")
        self.assertEqual(self.check(b"", "a.xlsx"), "invalid_file")
        self.assertEqual(self.check(b"PK\x03\x04garbage", "a.xlsx"), "invalid_file")

    def test_zip_of_the_wrong_kind(self):
        self.assertEqual(self.check(examples.build_purchase_xlsx(), "a.docx"), "invalid_file")
        self.assertEqual(self.check(examples.build_expense_docx(), "a.xlsx"), "invalid_file")
        self.assertEqual(self.check(zip_bytes({"readme.txt": "hi"}), "a.docx"), "invalid_file")

    def test_macro_files_renamed_are_refused(self):
        zin = zipfile.ZipFile(io.BytesIO(examples.build_expense_docx()))
        members = {n: zin.read(n) for n in zin.namelist()}
        macro = dict(members)
        macro["[Content_Types].xml"] = members["[Content_Types].xml"].replace(
            b"wordprocessingml.document.main+xml", b"wordprocessingml.document.macroEnabled.main+xml"
        )
        self.assertEqual(self.check(zip_bytes(macro), "a.docx"), "invalid_file_type")
        with_vba = dict(members, **{"word/vbaProject.bin": b"\x00"})
        self.assertEqual(self.check(zip_bytes(with_vba), "a.docx"), "invalid_file_type")

    def test_zip_bomb_is_stopped_from_the_directory(self):
        zin = zipfile.ZipFile(io.BytesIO(examples.build_expense_docx()))
        members = {n: zin.read(n) for n in zin.namelist()}
        members["word/bomb.bin"] = b"\x00" * (101 * 1024 * 1024)  # ~100 KB once compressed
        data = zip_bytes(members)
        self.assertLess(len(data), upload.MAX_BYTES)
        self.assertEqual(self.check(data, "a.docx"), "uncompressed_too_large")

    def test_too_big_file(self):
        big = examples.build_expense_docx() + b"\x00" * (upload.MAX_BYTES + 1)
        self.assertEqual(self.check(big, "a.docx"), "file_too_large")
