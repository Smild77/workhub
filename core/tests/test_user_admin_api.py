"""User and group management (/api/admin) and the forced password change."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import override_settings

from core import registry
from core.models import ApiToken, AuditLog, Level, ModuleAccess, Profile

from .test_api import ApiTestCase, grant, make_user

User = get_user_model()

GOOD = "Tr1cky-pass-98"


class AdminBase(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.admin = make_user("boss", first_name="Boss", is_superuser=True, is_staff=True)
        self.staff = make_user("clerk", first_name="Clerk", is_staff=True)
        self.plain = make_user("somchai", first_name="Somchai", last_name="Jaidee", email="s@example.com")
        Profile.objects.create(user=self.plain, department="Planning")
        self.it = Group.objects.create(name="IT")
        self.hr = Group.objects.create(name="HR")
        self.plain.groups.add(self.it)

    def as_(self, username):
        r = self.login(username)
        self.assertEqual(r.status_code, 200, r.content)

    def patch(self, path, data):
        import json

        return self.client.patch(
            path, json.dumps(data), content_type="application/json", HTTP_X_CSRFTOKEN=self.csrf()
        )

    def delete(self, path):
        return self.client.delete(path, HTTP_X_CSRFTOKEN=self.csrf())

    def new_user_payload(self, **extra):
        data = {"username": "newbie", "first_name": "New", "last_name": "Bie", "email": "n@example.com",
                "department": "Sales", "group_ids": [self.it.pk], "password": GOOD}
        data.update(extra)
        return data


class AccessTests(AdminBase):
    ENDPOINTS = [
        ("get", "/api/admin/users"),
        ("post", "/api/admin/users"),
        ("get", "/api/admin/users/1"),
        ("patch", "/api/admin/users/1"),
        ("post", "/api/admin/users/1/reset-password"),
        ("post", "/api/admin/users/1/deactivate"),
        ("post", "/api/admin/users/1/activate"),
        ("post", "/api/admin/users/batch-groups"),
        ("get", "/api/admin/groups"),
        ("post", "/api/admin/groups"),
        ("patch", "/api/admin/groups/1"),
        ("delete", "/api/admin/groups/1"),
        ("get", "/api/admin/modules"),
    ]

    def call(self, method, path):
        if method == "get":
            return self.client.get(path)
        if method == "delete":
            return self.delete(path)
        bodies = {  # valid bodies, so the answer comes from the permission check and not from the schema
            "/api/admin/users": {"username": "x", "password": GOOD},
            "/api/admin/users/1/reset-password": {"password": GOOD},
            "/api/admin/users/batch-groups": {"user_ids": [1]},
            "/api/admin/groups": {"name": "x"},
        }
        body = bodies.get(path, {})
        return self.patch(path, body) if method == "patch" else self.post(path, body)

    def test_anonymous_gets_401(self):
        for method, path in self.ENDPOINTS:
            r = self.call(method, path)
            self.assertEqual(r.status_code, 401, f"{method} {path}")

    def test_non_staff_gets_403(self):
        grant(self.plain, "maintenance", Level.MANAGE)  # module manager is still not a system admin
        self.as_("somchai")
        for method, path in self.ENDPOINTS:
            r = self.call(method, path)
            self.assertEqual(r.status_code, 403, f"{method} {path}")
            self.assertEqual(r.json()["code"], "forbidden")

    def test_staff_is_allowed(self):
        self.as_("clerk")
        self.assertEqual(self.client.get("/api/admin/users").status_code, 200)
        self.assertEqual(self.client.get("/api/admin/groups").status_code, 200)

    def test_modules_lists_the_registry(self):
        self.as_("clerk")
        body = self.client.get("/api/admin/modules").json()
        self.assertEqual({m["key"] for m in body}, {s.key for s in registry.all_modules()})
        self.assertEqual(set(body[0]), {"key", "name", "ready"})


class ListUsersTests(AdminBase):
    def test_item_shape_and_actions(self):
        self.as_("boss")
        body = self.client.get("/api/admin/users").json()
        self.assertEqual(set(body), {"items", "count", "page", "pages"})
        item = next(i for i in body["items"] if i["username"] == "somchai")
        self.assertEqual(item["full_name"], "Somchai Jaidee")
        self.assertEqual(item["department"], "Planning")
        self.assertEqual(item["groups"], [{"id": self.it.pk, "name": "IT"}])
        self.assertFalse(item["must_change_password"])
        self.assertEqual(item["actions"], ["edit", "reset_password", "deactivate"])
        me = next(i for i in body["items"] if i["username"] == "boss")
        self.assertNotIn("deactivate", me["actions"])  # not yourself

    def test_user_without_profile_row_is_listed(self):
        self.as_("boss")
        item = next(i for i in self.client.get("/api/admin/users").json()["items"] if i["username"] == "clerk")
        self.assertEqual(item["department"], "")

    def test_filters(self):
        self.as_("boss")
        inactive = make_user("gone", first_name="Gone", is_active=False)
        by_group = self.client.get(f"/api/admin/users?group_id={self.it.pk}").json()
        self.assertEqual([i["username"] for i in by_group["items"]], ["somchai"])
        by_status = self.client.get("/api/admin/users?status=inactive").json()
        self.assertEqual([i["username"] for i in by_status["items"]], ["gone"])
        active = self.client.get("/api/admin/users?status=active").json()
        self.assertNotIn(inactive.username, [i["username"] for i in active["items"]])
        self.assertEqual(self.client.get("/api/admin/users?status=bogus").status_code, 400)

    def test_search_words_over_name_email_department(self):
        self.as_("boss")

        def names(q):
            return [i["username"] for i in self.client.get("/api/admin/users", {"q": q}).json()["items"]]

        self.assertEqual(names("jaidee"), ["somchai"])
        self.assertEqual(names("somchai planning"), ["somchai"])  # every word must match
        self.assertEqual(names("s@example"), ["somchai"])
        self.assertEqual(names("PLANN"), ["somchai"])
        self.assertEqual(names("nobody-like-this"), [])

    def test_pagination(self):
        self.as_("boss")
        for i in range(30):
            make_user(f"u{i:02d}")
        body = self.client.get("/api/admin/users?size=10&page=2").json()
        self.assertEqual((body["page"], len(body["items"])), (2, 10))
        self.assertEqual(body["count"], User.objects.count())

    def test_get_one_and_404(self):
        self.as_("boss")
        self.assertEqual(self.client.get(f"/api/admin/users/{self.plain.pk}").json()["username"], "somchai")
        self.assertEqual(self.client.get("/api/admin/users/99999").status_code, 404)


class CreateUserTests(AdminBase):
    def test_create(self):
        self.as_("clerk")
        r = self.post("/api/admin/users", self.new_user_payload())
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertEqual(body["groups"], [{"id": self.it.pk, "name": "IT"}])
        self.assertTrue(body["must_change_password"])  # default
        self.assertEqual(body["department"], "Sales")
        user = User.objects.get(username="newbie")
        self.assertTrue(user.check_password(GOOD))
        self.assertFalse(user.is_staff)
        self.assertTrue(user.profile.must_change_password)

    def test_must_change_password_can_be_off(self):
        self.as_("clerk")
        r = self.post("/api/admin/users", self.new_user_payload(must_change_password=False))
        self.assertFalse(r.json()["must_change_password"])

    def test_username_unique_ignoring_case(self):
        self.as_("clerk")
        r = self.post("/api/admin/users", self.new_user_payload(username="SOMCHAI"))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["code"], "username_taken")
        self.assertEqual(r.json()["errors"][0]["field"], "username")

    def test_username_rules(self):
        self.as_("clerk")
        for bad in ["has space", "bad/slash", "a" * 151, "   "]:
            r = self.post("/api/admin/users", self.new_user_payload(username=bad))
            self.assertEqual(r.status_code, 400, bad)
            self.assertIn(r.json()["code"], {"invalid_username", "too_long", "required"}, bad)
        ok = self.post("/api/admin/users", self.new_user_payload(username="a.b-c_d+e@f"))
        self.assertEqual(ok.status_code, 201, ok.content)

    def test_password_validators(self):
        self.as_("clerk")
        cases = {
            "short1": "password_too_short",
            "12345678901": "password_entirely_numeric",
            "password": "password_too_common",
            "newbie1234": "password_too_similar",
        }
        for pw, code in cases.items():
            r = self.post("/api/admin/users", self.new_user_payload(password=pw))
            self.assertEqual(r.status_code, 400, pw)
            codes = {e["code"] for e in r.json()["errors"]}
            self.assertIn(code, codes, (pw, codes))
            self.assertTrue(all(e["field"] == "password" for e in r.json()["errors"]))
        self.assertFalse(User.objects.filter(username="newbie").exists())
        r = self.post("/api/admin/users", self.new_user_payload(password=""))
        self.assertEqual(r.json()["code"], "required")

    def test_field_checks(self):
        self.as_("clerk")
        self.assertEqual(self.post("/api/admin/users", self.new_user_payload(email="nope")).json()["code"], "invalid_email")
        self.assertEqual(self.post("/api/admin/users", self.new_user_payload(department="x" * 101)).json()["code"], "too_long")
        r = self.post("/api/admin/users", self.new_user_payload(group_ids=[99999]))
        self.assertEqual(r.json()["code"], "group_not_found")
        self.assertEqual(self.post("/api/admin/users", {"username": "x"}).status_code, 422)  # password missing

    def test_only_superuser_may_make_staff(self):
        self.as_("clerk")
        r = self.post("/api/admin/users", self.new_user_payload(is_staff=True))
        self.assertEqual(r.status_code, 403)
        self.assertFalse(User.objects.filter(username="newbie").exists())
        self.client.logout()
        self.as_("boss")
        r = self.post("/api/admin/users", self.new_user_payload(is_staff=True))
        self.assertEqual(r.status_code, 201)
        self.assertTrue(r.json()["is_staff"])

    def test_audit_has_who_and_what_but_no_password(self):
        self.as_("clerk")
        self.post("/api/admin/users", self.new_user_payload())
        entry = AuditLog.objects.get(action="user_create")
        self.assertEqual(entry.actor, self.staff)
        self.assertIn("newbie", entry.message)
        self.assertIn("IT", entry.message)
        self.assertNotIn(GOOD, entry.message)
        self.assertEqual(entry.object_repr, "newbie")


class UpdateUserTests(AdminBase):
    def test_patch_fields_and_groups(self):
        self.as_("clerk")
        r = self.patch(
            f"/api/admin/users/{self.plain.pk}",
            {"first_name": "Somchai2", "department": "IT dept", "group_ids": [self.hr.pk], "must_change_password": True},
        )
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(body["first_name"], "Somchai2")
        self.assertEqual(body["department"], "IT dept")
        self.assertEqual([g["name"] for g in body["groups"]], ["HR"])
        self.assertTrue(body["must_change_password"])
        self.assertEqual(body["last_name"], "Jaidee")  # not sent -> untouched
        self.assertEqual(self.patch(f"/api/admin/users/{self.plain.pk}", {"group_ids": []}).json()["groups"], [])

    def test_patch_cannot_change_username_or_password(self):
        self.as_("clerk")
        self.patch(f"/api/admin/users/{self.plain.pk}", {"username": "hacker", "password": "x"})
        self.plain.refresh_from_db()
        self.assertEqual(self.plain.username, "somchai")
        self.assertTrue(self.plain.check_password("pw-123456-xyz"))

    def test_patch_validation(self):
        self.as_("clerk")
        url = f"/api/admin/users/{self.plain.pk}"
        self.assertEqual(self.patch(url, {"email": "bad"}).json()["code"], "invalid_email")
        self.assertEqual(self.patch(url, {"group_ids": [424242]}).json()["code"], "group_not_found")
        self.assertEqual(self.patch("/api/admin/users/99999", {}).status_code, 404)

    def test_staff_flag_needs_superuser(self):
        self.as_("clerk")
        url = f"/api/admin/users/{self.plain.pk}"
        self.assertEqual(self.patch(url, {"is_staff": True}).status_code, 403)
        self.assertEqual(self.patch(url, {"is_staff": False, "first_name": "Same"}).status_code, 200)  # unchanged value
        self.client.logout()
        self.as_("boss")
        r = self.patch(url, {"is_staff": True})
        self.assertTrue(r.json()["is_staff"])

    def test_staff_cannot_touch_a_superuser(self):
        self.as_("clerk")
        url = f"/api/admin/users/{self.admin.pk}"
        self.assertEqual(self.patch(url, {"first_name": "Pwned"}).status_code, 403)
        self.assertEqual(self.post(f"{url}/reset-password", {"password": GOOD}).status_code, 403)
        self.assertEqual(self.post(f"{url}/deactivate").status_code, 403)
        self.assertEqual(self.post("/api/admin/users/batch-groups", {"user_ids": [self.admin.pk], "add_group_ids": [self.it.pk]}).status_code, 403)
        item = next(i for i in self.client.get("/api/admin/users").json()["items"] if i["username"] == "boss")
        self.assertEqual(item["actions"], [])
        self.assertFalse(self.admin.groups.exists())


class ResetPasswordTests(AdminBase):
    def test_reset_sets_password_flag_and_kills_sessions(self):
        from django.test import Client

        victim = Client(enforce_csrf_checks=True)
        victim.get("/api/auth/csrf")
        r = victim.post(
            "/api/auth/login",
            '{"username": "somchai", "password": "pw-123456-xyz"}',
            content_type="application/json",
            HTTP_X_CSRFTOKEN=victim.cookies["csrftoken"].value,
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(victim.get("/api/me").status_code, 200)

        self.as_("clerk")
        r = self.post(f"/api/admin/users/{self.plain.pk}/reset-password", {"password": GOOD})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["must_change_password"])
        self.plain.refresh_from_db()
        self.assertTrue(self.plain.check_password(GOOD))
        self.assertEqual(victim.get("/api/me").status_code, 401)  # the old session is dead

    def test_reset_revokes_every_api_token(self):
        t1, raw1 = ApiToken.issue(self.plain, "a")
        t2, raw2 = ApiToken.issue(self.plain, "b")
        other_token, other_raw = ApiToken.issue(self.staff, "not his")
        for raw in (raw1, raw2):
            self.assertEqual(self.client.get("/api/me", HTTP_AUTHORIZATION=f"Bearer {raw}").status_code, 200)
        self.as_("clerk")
        self.post(f"/api/admin/users/{self.plain.pk}/reset-password", {"password": GOOD})
        self.client.logout()
        for raw in (raw1, raw2):
            self.assertEqual(self.client.get("/api/me", HTTP_AUTHORIZATION=f"Bearer {raw}").status_code, 401)
        self.assertEqual(self.client.get("/api/me", HTTP_AUTHORIZATION=f"Bearer {other_raw}").status_code, 200)
        self.assertEqual(ApiToken.objects.filter(user=self.plain, revoked=False).count(), 0)
        self.assertIn("revoked 2 API token(s)", AuditLog.objects.get(action="user_password_reset").message)

    def test_own_password_change_keeps_tokens(self):
        _, raw = ApiToken.issue(self.plain, "a")
        self.as_("somchai")
        self.post("/api/auth/password", {"old_password": "pw-123456-xyz", "new_password": GOOD})
        self.assertEqual(self.client.get("/api/me", HTTP_AUTHORIZATION=f"Bearer {raw}").status_code, 200)

    def test_must_change_false(self):
        self.as_("clerk")
        r = self.post(f"/api/admin/users/{self.plain.pk}/reset-password", {"password": GOOD, "must_change_password": False})
        self.assertFalse(r.json()["must_change_password"])

    def test_validators_apply(self):
        self.as_("clerk")
        r = self.post(f"/api/admin/users/{self.plain.pk}/reset-password", {"password": "somchai1"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("password_too_similar", {e["code"] for e in r.json()["errors"]})
        self.plain.refresh_from_db()
        self.assertTrue(self.plain.check_password("pw-123456-xyz"))

    def test_resetting_yourself_keeps_your_session(self):
        self.as_("clerk")
        r = self.post(f"/api/admin/users/{self.staff.pk}/reset-password", {"password": GOOD, "must_change_password": False})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get("/api/me").status_code, 200)

    def test_audit_never_holds_the_password(self):
        self.as_("clerk")
        self.post(f"/api/admin/users/{self.plain.pk}/reset-password", {"password": GOOD})
        entry = AuditLog.objects.get(action="user_password_reset")
        self.assertEqual(entry.actor, self.staff)
        self.assertIn("somchai", entry.message)
        self.assertNotIn(GOOD, entry.message)
        for e in AuditLog.objects.all():
            self.assertNotIn(GOOD, e.message)


class ActivationTests(AdminBase):
    def test_deactivate_and_activate(self):
        self.as_("clerk")
        r = self.post(f"/api/admin/users/{self.plain.pk}/deactivate")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()["is_active"])
        self.assertEqual(r.json()["actions"], ["edit", "reset_password", "activate"])
        self.assertTrue(AuditLog.objects.filter(action="user_deactivate", actor=self.staff).exists())
        # a deactivated person cannot log in
        self.client.logout()
        self.assertEqual(self.login("somchai", "pw-123456-xyz").status_code, 400)
        self.as_("clerk")
        r = self.post(f"/api/admin/users/{self.plain.pk}/activate")
        self.assertTrue(r.json()["is_active"])
        self.assertTrue(AuditLog.objects.filter(action="user_activate").exists())

    def test_deactivating_logs_them_out(self):
        from django.test import Client

        victim = Client(enforce_csrf_checks=True)
        victim.get("/api/auth/csrf")
        victim.post("/api/auth/login", '{"username": "somchai", "password": "pw-123456-xyz"}',
                    content_type="application/json", HTTP_X_CSRFTOKEN=victim.cookies["csrftoken"].value)
        self.assertEqual(victim.get("/api/me").status_code, 200)
        self.as_("clerk")
        self.post(f"/api/admin/users/{self.plain.pk}/deactivate")
        self.assertEqual(victim.get("/api/me").status_code, 401)

    def test_deactivated_api_token_stops_working(self):
        _, raw = ApiToken.issue(self.plain, "t")
        self.assertEqual(self.client.get("/api/me", HTTP_AUTHORIZATION=f"Bearer {raw}").status_code, 200)
        self.as_("clerk")
        self.post(f"/api/admin/users/{self.plain.pk}/deactivate")
        self.client.logout()
        self.assertEqual(self.client.get("/api/me", HTTP_AUTHORIZATION=f"Bearer {raw}").status_code, 401)

    def test_cannot_deactivate_yourself(self):
        self.as_("clerk")
        r = self.post(f"/api/admin/users/{self.staff.pk}/deactivate")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["code"], "cannot_deactivate_self")
        self.staff.refresh_from_db()
        self.assertTrue(self.staff.is_active)

    def test_deactivating_another_admin_is_fine_while_you_remain(self):
        other = make_user("boss2", is_superuser=True, is_staff=True)
        self.as_("boss")
        self.assertEqual(self.post(f"/api/admin/users/{other.pk}/deactivate").status_code, 200)
        self.assertEqual(self.post(f"/api/admin/users/{other.pk}/deactivate").status_code, 200)  # idempotent
        self.assertEqual(AuditLog.objects.filter(action="user_deactivate").count(), 1)

    def test_a_superuser_stays_admin_without_the_staff_flag(self):
        self.as_("boss")
        r = self.patch(f"/api/admin/users/{self.admin.pk}", {"is_staff": False})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get("/api/admin/users").status_code, 200)  # still an administrator


class LastAdminRuleTests(AdminBase):
    """Over HTTP the caller is always another active administrator, so this rule is the safety
    net for a caller that is not one (and for races). Tested on the service functions."""

    def setUp(self):
        super().setUp()
        User.objects.filter(pk__in=[self.admin.pk, self.staff.pk]).update(is_active=False)
        self.sole = make_user("sole", is_staff=True)  # the only active administrator
        self.outsider = make_user("outsider", is_superuser=True, is_active=False)  # may touch flags, is no admin

    def test_cannot_deactivate_last_admin(self):
        from core import user_admin
        from core.errors import Conflict

        with self.assertRaises(Conflict) as cm:
            user_admin.set_active(self.outsider, self.sole, False)
        self.assertEqual(cm.exception.code, "last_admin")
        self.sole.refresh_from_db()
        self.assertTrue(self.sole.is_active)

    def test_cannot_unstaff_last_admin(self):
        from core import user_admin
        from core.errors import Conflict

        with self.assertRaises(Conflict) as cm:
            user_admin.update_user(self.outsider, self.sole, {"is_staff": False})
        self.assertEqual(cm.exception.code, "last_admin")
        self.sole.refresh_from_db()
        self.assertTrue(self.sole.is_staff)

    def test_not_the_last_when_another_admin_is_active(self):
        from core import user_admin

        User.objects.filter(pk=self.staff.pk).update(is_active=True)
        user_admin.set_active(self.outsider, self.sole, False)
        self.sole.refresh_from_db()
        self.assertFalse(self.sole.is_active)

    def test_self_deactivation_is_refused_first(self):
        from core import user_admin
        from core.errors import Conflict

        with self.assertRaises(Conflict) as cm:
            user_admin.set_active(self.sole, self.sole, False)
        self.assertEqual(cm.exception.code, "cannot_deactivate_self")

    def test_actions_hide_deactivate_for_the_last_admin(self):
        from core import user_admin

        self.assertNotIn("deactivate", user_admin.actions_for(self.outsider, self.sole))


class BatchGroupsTests(AdminBase):
    def test_add_and_remove(self):
        other = make_user("other")
        self.as_("clerk")
        r = self.post(
            "/api/admin/users/batch-groups",
            {"user_ids": [self.plain.pk, other.pk], "add_group_ids": [self.hr.pk], "remove_group_ids": [self.it.pk]},
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json(), {"updated": 2})
        self.assertEqual(set(self.plain.groups.values_list("name", flat=True)), {"HR"})
        self.assertEqual(set(other.groups.values_list("name", flat=True)), {"HR"})
        entry = AuditLog.objects.get(action="user_batch_groups")
        self.assertEqual(entry.actor, self.staff)
        self.assertIn("other", entry.message)
        self.assertIn("HR", entry.message)

    def test_validation_and_all_or_nothing(self):
        self.as_("clerk")
        url = "/api/admin/users/batch-groups"
        self.assertEqual(self.post(url, {"user_ids": [], "add_group_ids": [self.hr.pk]}).json()["code"], "required")
        self.assertEqual(self.post(url, {"user_ids": [self.plain.pk]}).json()["code"], "required")
        both = {"user_ids": [self.plain.pk], "add_group_ids": [self.hr.pk], "remove_group_ids": [self.hr.pk]}
        self.assertEqual(self.post(url, both).json()["code"], "groups_overlap")
        self.assertEqual(self.post(url, {"user_ids": [self.plain.pk], "add_group_ids": [4242]}).json()["code"], "group_not_found")
        r = self.post(url, {"user_ids": [self.plain.pk, 4242], "add_group_ids": [self.hr.pk]})
        self.assertEqual(r.json()["code"], "user_not_found")
        self.assertEqual(set(self.plain.groups.values_list("name", flat=True)), {"IT"})  # nothing changed


class GroupTests(AdminBase):
    def test_list_has_members_and_all_module_levels(self):
        ModuleAccess.objects.create(group=self.it, module="maintenance", level=Level.USE)
        self.as_("clerk")
        groups = {g["name"]: g for g in self.client.get("/api/admin/groups").json()}
        self.assertEqual(groups["IT"]["member_count"], 1)
        self.assertEqual(groups["HR"]["member_count"], 0)
        keys = {s.key for s in registry.all_modules()}
        self.assertEqual(set(groups["IT"]["levels"]), keys)
        self.assertEqual(groups["IT"]["levels"]["maintenance"], Level.USE)
        self.assertEqual(groups["HR"]["levels"]["maintenance"], 0)

    def test_create_with_levels(self):
        self.as_("clerk")
        r = self.post("/api/admin/groups", {"name": "Safety", "levels": {"maintenance": 1, "review": 3, "documents": 0}})
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertEqual((body["levels"]["maintenance"], body["levels"]["review"], body["levels"]["documents"]), (1, 3, 0))
        group = Group.objects.get(name="Safety")
        self.assertEqual(group.module_access.count(), 2)  # level 0 is stored as "no row"
        self.assertTrue(AuditLog.objects.filter(action="group_create", actor=self.staff).exists())

    def test_create_validation(self):
        self.as_("clerk")
        self.assertEqual(self.post("/api/admin/groups", {"name": "it"}).json()["code"], "name_taken")  # ignoring case
        self.assertEqual(self.post("/api/admin/groups", {"name": "  "}).json()["code"], "required")
        self.assertEqual(self.post("/api/admin/groups", {"name": "x" * 151}).json()["code"], "too_long")
        self.assertEqual(self.post("/api/admin/groups", {"name": "A", "levels": {"nope": 1}}).json()["code"], "unknown_module")
        self.assertEqual(self.post("/api/admin/groups", {"name": "A", "levels": {"maintenance": 9}}).json()["code"], "invalid_choice")
        self.assertFalse(Group.objects.filter(name="A").exists())

    def test_patch_rename_and_levels_change_access(self):
        ModuleAccess.objects.create(group=self.it, module="maintenance", level=Level.VIEW)
        self.as_("clerk")
        r = self.patch(f"/api/admin/groups/{self.it.pk}", {"name": "IT team", "levels": {"maintenance": 3, "review": 2}})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["name"], "IT team")
        self.assertEqual(r.json()["levels"]["maintenance"], 3)
        self.assertEqual(r.json()["levels"]["review"], 2)
        # somchai is in the group: his access changed with it
        from core.permissions import get_level

        fresh = User.objects.get(pk=self.plain.pk)
        self.assertEqual(get_level(fresh, "maintenance"), Level.MANAGE)
        # setting a level to 0 removes it; omitted modules are left alone
        r = self.patch(f"/api/admin/groups/{self.it.pk}", {"levels": {"maintenance": 0}})
        self.assertEqual(r.json()["levels"]["maintenance"], 0)
        self.assertEqual(r.json()["levels"]["review"], 2)
        log = AuditLog.objects.filter(action="group_update").first()
        self.assertEqual(log.actor, self.staff)

    def test_patch_name_conflict_and_404(self):
        self.as_("clerk")
        self.assertEqual(self.patch(f"/api/admin/groups/{self.it.pk}", {"name": "HR"}).json()["code"], "name_taken")
        self.assertEqual(self.patch(f"/api/admin/groups/{self.it.pk}", {"name": "IT"}).status_code, 200)  # same name
        self.assertEqual(self.patch("/api/admin/groups/99999", {"name": "x"}).status_code, 404)

    def test_delete_empty_group(self):
        self.as_("clerk")
        ModuleAccess.objects.create(group=self.hr, module="maintenance", level=Level.VIEW)
        r = self.delete(f"/api/admin/groups/{self.hr.pk}")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(Group.objects.filter(pk=self.hr.pk).exists())
        self.assertFalse(ModuleAccess.objects.filter(group_id=self.hr.pk).exists())
        self.assertTrue(AuditLog.objects.filter(action="group_delete").exists())

    def test_cannot_delete_group_with_members(self):
        self.as_("clerk")
        r = self.delete(f"/api/admin/groups/{self.it.pk}")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["code"], "group_has_members")
        self.assertTrue(Group.objects.filter(pk=self.it.pk).exists())

    def test_cannot_delete_group_used_by_a_review_step(self):
        from reviews.models import ReviewRoute, RouteStep

        route = ReviewRoute.objects.create(name="r")
        RouteStep.objects.create(route=route, order=1, name="s", reviewer_group=self.hr)
        self.as_("clerk")
        r = self.delete(f"/api/admin/groups/{self.hr.pk}")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["code"], "group_in_use")
        self.assertTrue(Group.objects.filter(pk=self.hr.pk).exists())

    def test_cannot_delete_group_used_by_a_document_category(self):
        from documents.models import Category

        cat = Category.objects.create(name="Finance", prefix="FN")
        cat.groups.add(self.hr)
        self.as_("clerk")
        r = self.delete(f"/api/admin/groups/{self.hr.pk}")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["code"], "group_in_use")

    def test_technician_group_is_protected(self):
        with override_settings(WORKHUB_TECHNICIAN_GROUP="HR"):
            self.as_("clerk")
            self.assertEqual(self.delete(f"/api/admin/groups/{self.hr.pk}").json()["code"], "group_in_use")
            self.assertEqual(self.patch(f"/api/admin/groups/{self.hr.pk}", {"name": "HR2"}).json()["code"], "group_in_use")
            self.assertEqual(self.patch(f"/api/admin/groups/{self.hr.pk}", {"levels": {"review": 1}}).status_code, 200)


class ForcedPasswordChangeTests(AdminBase):
    def setUp(self):
        super().setUp()
        Profile.objects.filter(user=self.plain).update(must_change_password=True)
        grant(self.plain, "maintenance", Level.USE)

    def test_me_reports_the_flag(self):
        self.as_("somchai")
        me = self.client.get("/api/me")
        self.assertEqual(me.status_code, 200)
        self.assertTrue(me.json()["must_change_password"])
        self.client.logout()
        self.as_("clerk")
        self.assertFalse(self.client.get("/api/me").json()["must_change_password"])

    def test_everything_else_is_refused(self):
        self.as_("somchai")
        for path in ["/api/me/work", "/api/notifications", "/api/notifications/count", "/api/me/tokens", "/api/maintenance/tickets", "/api/reviews/requests"]:
            r = self.client.get(path)
            self.assertEqual(r.status_code, 403, path)
            self.assertEqual(r.json()["code"], "password_change_required", path)
        r = self.client.put("/api/me/theme", '{"theme": "dark"}', content_type="application/json", HTTP_X_CSRFTOKEN=self.csrf())
        self.assertEqual(r.json()["code"], "password_change_required")

    def test_allowed_calls_still_work(self):
        self.as_("somchai")
        self.assertEqual(self.client.get("/api/config").status_code, 200)
        self.assertEqual(self.client.get("/api/auth/csrf").status_code, 200)
        self.assertEqual(self.client.get("/api/me").status_code, 200)
        self.assertEqual(self.post("/api/auth/logout").status_code, 200)

    def test_api_token_is_refused_too(self):
        _, raw = ApiToken.issue(self.plain, "t")
        r = self.client.get("/api/notifications", HTTP_AUTHORIZATION=f"Bearer {raw}")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["code"], "password_change_required")

    def test_changing_the_password_clears_it(self):
        self.as_("somchai")
        r = self.post("/api/auth/password", {"old_password": "pw-123456-xyz", "new_password": GOOD})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(Profile.objects.get(user=self.plain).must_change_password)
        self.assertEqual(self.client.get("/api/notifications").status_code, 200)
        self.assertFalse(self.client.get("/api/me").json()["must_change_password"])

    def test_a_failed_change_keeps_the_flag(self):
        self.as_("somchai")
        r = self.post("/api/auth/password", {"old_password": "pw-123456-xyz", "new_password": "pw-123456-xyz"})
        self.assertEqual(r.json()["code"], "password_unchanged")
        r = self.post("/api/auth/password", {"old_password": "pw-123456-xyz", "new_password": "short"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.get("/api/notifications").status_code, 403)

    def test_login_still_works_and_flag_survives_a_reset(self):
        self.as_("clerk")
        self.post(f"/api/admin/users/{self.plain.pk}/reset-password", {"password": GOOD})
        self.client.logout()
        self.assertEqual(self.login("somchai", GOOD).status_code, 200)
        self.assertEqual(self.client.get("/api/notifications").status_code, 403)

    def test_admin_endpoints_are_blocked_for_a_flagged_admin(self):
        Profile.objects.update_or_create(user=self.staff, defaults={"must_change_password": True})
        self.as_("clerk")
        r = self.client.get("/api/admin/users")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["code"], "password_change_required")
