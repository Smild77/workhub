from core.models import Profile
from core.tests.test_api import ApiTestCase, make_user


class DepartmentApiTests(ApiTestCase):
    def put(self, data):
        import json

        return self.client.put(
            "/api/me/department", json.dumps(data), content_type="application/json", HTTP_X_CSRFTOKEN=self.csrf()
        )

    def test_needs_login(self):
        self.assertEqual(self.put({"department": "บัญชี"}).status_code, 401)

    def test_set_and_read_in_me(self):
        user = make_user()
        self.login()
        self.assertEqual(self.client.get("/api/me").json()["department"], "")
        self.assertEqual(self.put({"department": "  ฝ่ายบัญชี "}).status_code, 200)
        self.assertEqual(Profile.for_user(user).department, "ฝ่ายบัญชี")
        self.assertEqual(self.client.get("/api/me").json()["department"], "ฝ่ายบัญชี")
        self.assertEqual(self.put({"department": ""}).status_code, 200)  # can be cleared
        self.assertEqual(self.client.get("/api/me").json()["department"], "")

    def test_too_long(self):
        make_user()
        self.login()
        r = self.put({"department": "ก" * 101})
        self.assertEqual(r.status_code, 400)
        self.assertEqual((r.json()["code"], r.json()["errors"][0]["field"]), ("too_long", "department"))
