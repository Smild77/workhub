from django.test import SimpleTestCase

from documents.templating.bahttext import bahttext


class BahtTextTests(SimpleTestCase):
    def test_known_amounts(self):
        cases = {
            "0": "ศูนย์บาทถ้วน",
            "1": "หนึ่งบาทถ้วน",
            "2": "สองบาทถ้วน",
            "10": "สิบบาทถ้วน",
            "11": "สิบเอ็ดบาทถ้วน",
            "20": "ยี่สิบบาทถ้วน",
            "21": "ยี่สิบเอ็ดบาทถ้วน",
            "101": "หนึ่งร้อยเอ็ดบาทถ้วน",
            "1000": "หนึ่งพันบาทถ้วน",
            "100000": "หนึ่งแสนบาทถ้วน",
            "1000000": "หนึ่งล้านบาทถ้วน",
            "1000001": "หนึ่งล้านเอ็ดบาทถ้วน",
            "1250": "หนึ่งพันสองร้อยห้าสิบบาทถ้วน",
            "1250.50": "หนึ่งพันสองร้อยห้าสิบบาทห้าสิบสตางค์",
            "0.50": "ห้าสิบสตางค์",
            "0.01": "หนึ่งสตางค์",
            "21000021.21": "ยี่สิบเอ็ดล้านยี่สิบเอ็ดบาทยี่สิบเอ็ดสตางค์",
            "1234567.89": "หนึ่งล้านสองแสนสามหมื่นสี่พันห้าร้อยหกสิบเจ็ดบาทแปดสิบเก้าสตางค์",
        }
        for amount, words in cases.items():
            with self.subTest(amount=amount):
                self.assertEqual(bahttext(amount), words)

    def test_rounds_to_satang_half_up(self):
        self.assertEqual(bahttext("1.005"), "หนึ่งบาทหนึ่งสตางค์")
        self.assertEqual(bahttext("1.994"), "หนึ่งบาทเก้าสิบเก้าสตางค์")

    def test_negative_is_refused(self):
        with self.assertRaises(ValueError):
            bahttext("-1")
