# covers: ** reason: it loads a library through ctypes, which observe cannot record
from __future__ import annotations

import json
import unittest
from types import ModuleType, SimpleNamespace

from . import PROJECT_ROOT
from ._fake_frappe import FakeFrappe, run_script

SCRIPT = PROJECT_ROOT / "roles/web-app-erpnext/files/python/apply/integration.py"
RIGHTS = ("select", "read", "write", "create", "delete", "report", "export", "share")
EMAIL = "sync@infinito.example"
FIELD = {"fieldname": "partner_number", "label": "Number", "fieldtype": "Data"}
ORDER = {
    "account": {
        "username": "sync",
        "email": EMAIL,
        "firstname": "Sync",
        "lastname": "Partner",
        "password": "account-password",
    },
    "token": "keykeysecsec",
    "role": {
        "name": "Sync with a partner",
        "rights": {"Customer": ["read", "write"], "Contact": ["read"]},
    },
    "only": {},
    "fields": {"Customer": [FIELD]},
}


class Site(FakeFrappe):
    """A fake site with the rights and the custom fields of Frappe."""

    class AuthenticationError(Exception):
        pass

    def check_password(self, user, pwd):
        held = self.records["User"][user].get("new_password")
        if held is None or held != pwd:
            raise self.AuthenticationError
        return user

    def _rule(self, doctype, role):
        rules = self.records.get("Custom DocPerm", {}).values()
        return next(
            rule for rule in rules if (rule["parent"], rule["role"]) == (doctype, role)
        )

    def add_permission(self, doctype, role, permlevel=0, ptype=None):
        self.seed(
            "Custom DocPerm",
            f"{doctype} {role}",
            parent=doctype,
            role=role,
            permlevel=permlevel,
            if_owner=0,
            read=1,
            export=1,
            **({} if ptype == "read" else {ptype: 1}),
        )

    def update_permission_property(self, doctype, role, permlevel, ptype, value=None):
        self._rule(doctype, role)[ptype] = value

    def create_custom_fields(self, fields):
        for doctype, wanted in fields.items():
            for field in wanted:
                name = f"{doctype}-{field['fieldname']}"
                self.seed("Custom Field", name, dt=doctype, **field)

    def _name_of(self, doctype, values):
        if doctype == "User Permission":
            return f"{values['user']} {values['allow']} {values['for_value']}"
        return super()._name_of(doctype, values)

    def get_all(self, doctype, filters=None, pluck=None, fields=None):
        rows = super().get_all(doctype, filters, pluck)
        return [{key: row[key] for key in fields} for row in rows] if fields else rows

    def delete_doc(self, doctype, name, ignore_permissions=False):
        del self.records[doctype][name]

    def modules(self):
        permissions = ModuleType("frappe.permissions")
        permissions.add_permission = self.add_permission
        permissions.get_rights = lambda: RIGHTS
        permissions.update_permission_property = self.update_permission_property
        path = "frappe.custom.doctype.custom_field.custom_field"
        custom_field = ModuleType(path)
        custom_field.create_custom_fields = self.create_custom_fields
        parents = [path.rsplit(".", depth)[0] for depth in range(1, 4)]
        modules = super().modules()
        modules["frappe.utils.password"].check_password = self.check_password
        return {
            **modules,
            **{name: ModuleType(name) for name in parents},
            path: custom_field,
            "frappe.permissions": permissions,
        }


class TestIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self.site = Site()

    def _run(self, **changes) -> bool:
        env = {
            "SITE_NAME": "next.erp.infinito.example",
            "ERPNEXT_INTEGRATION": json.dumps({**ORDER, **changes}),
        }
        return json.loads(run_script(SCRIPT, self.site, env))["changed"]

    def _user(self) -> dict:
        return self.site.records["User"][EMAIL]

    def _held(self, doctype: str) -> set[str]:
        rule = self.site.records["Custom DocPerm"][f"{doctype} {ORDER['role']['name']}"]
        return {name for name in RIGHTS if rule.get(name)}

    def test_the_account_holds_its_own_role_and_no_other(self) -> None:
        self.assertTrue(self._run())

        user = self._user()
        self.assertEqual([row.role for row in user["roles"]], [ORDER["role"]["name"]])
        self.assertEqual((user["api_key"], user["api_secret"]), ("keykey", "secsec"))
        self.assertTrue(self.site.db.committed)

    def test_the_role_holds_the_named_rights_and_no_right_frappe_adds(self) -> None:
        self._run()

        self.assertEqual(self._held("Customer"), {"read", "write"})
        self.assertEqual(self._held("Contact"), {"read"})

    def test_the_fields_are_made(self) -> None:
        self._run()

        field = self.site.records["Custom Field"]["Customer-partner_number"]
        self.assertEqual((field["dt"], field["label"]), ("Customer", "Number"))

    def test_a_second_run_changes_nothing(self) -> None:
        self._run()

        self.assertFalse(self._run())

    def test_what_somebody_added_by_hand_is_taken_back(self) -> None:
        self._run()
        self._user()["roles"].append(SimpleNamespace(role="System Manager"))
        self.site._rule("Customer", ORDER["role"]["name"])["delete"] = 1

        self.assertTrue(self._run())

        self.assertEqual(
            [row.role for row in self._user()["roles"]], [ORDER["role"]["name"]]
        )
        self.assertEqual(self._held("Customer"), {"read", "write"})

    def test_a_new_token_replaces_the_former_one(self) -> None:
        self._run()

        self.assertTrue(self._run(token="abcabcdefdef"))

        user = self._user()
        self.assertEqual((user["api_key"], user["api_secret"]), ("abcabc", "defdef"))

    def test_the_account_of_a_person_is_never_taken_over(self) -> None:
        theirs = {"first_name": "Dora", "roles": [SimpleNamespace(role="Accounts")]}
        for secrets in (
            {"new_password": "their own"},
            {},
            {"api_key": "keykey", "api_secret": "theirs"},
        ):
            with self.subTest(secrets=sorted(secrets)):
                self.site = Site()
                self.site.seed("User", EMAIL, **theirs, **secrets)

                with self.assertRaisesRegex(
                    SystemExit, f"the account {EMAIL} belongs to a person"
                ):
                    self._run()

                self.assertEqual(self._user(), {**theirs, **secrets, "name": EMAIL})
                self.assertEqual(set(self.site.records), {"User"})
                self.assertFalse(self.site.db.committed)

    def test_the_account_of_the_sync_is_known_by_its_token_or_by_its_password(
        self,
    ) -> None:
        self._run()
        account = {**ORDER["account"], "password": "another password"}

        self.assertFalse(self._run(account=account))
        self.assertTrue(self._run(token="abcabcdefdef"))

        self.assertEqual(self._user()["new_password"], "account-password")

    def test_a_rotation_of_the_token_and_the_password_reaches_the_account(self) -> None:
        self._run()
        account = {**ORDER["account"], "password": "rotated password"}
        rotated = {"account": account, "token": "abcabcdefdef"}

        self.assertTrue(self._run(**rotated))

        user = self._user()
        self.assertEqual((user["api_key"], user["api_secret"]), ("abcabc", "defdef"))
        self.assertEqual(user["new_password"], "rotated password")
        self.assertFalse(self._run(**rotated))

    def _reached(self) -> list[tuple]:
        return [
            (row["user"], row["allow"], row["applicable_for"], row["for_value"])
            for row in self.site.records.get("User Permission", {}).values()
        ]

    def test_the_account_reaches_only_the_named_customer(self) -> None:
        self._run()
        self.assertEqual(self._reached(), [])

        self.assertTrue(self._run(only={"Customer": ["Ticket sales"]}))
        self.assertEqual(
            self._reached(), [(EMAIL, "Customer", "Customer", "Ticket sales")]
        )
        self.assertFalse(self._run(only={"Customer": ["Ticket sales"]}))

    def test_another_named_customer_takes_the_place_of_the_former_one(self) -> None:
        self._run(only={"Customer": ["Ticket sales"]})

        self.assertTrue(self._run(only={"Customer": ["Events"]}))

        self.assertEqual(self._reached(), [(EMAIL, "Customer", "Customer", "Events")])

    def test_a_field_with_another_label_is_renamed(self) -> None:
        self._run()

        self.assertTrue(
            self._run(fields={"Customer": [{**FIELD, "label": "Number there"}]})
        )

        field = self.site.records["Custom Field"]["Customer-partner_number"]
        self.assertEqual(field["label"], "Number there")


if __name__ == "__main__":
    unittest.main()
