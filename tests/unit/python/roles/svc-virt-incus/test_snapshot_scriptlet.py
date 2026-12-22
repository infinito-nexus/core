from __future__ import annotations

import unittest
from types import SimpleNamespace

import starlark

from utils.cache.files import read_text

from ._incus import ROLE, VARS, render

TEMPLATE = read_text(str(ROLE / "templates" / "authorization.star.j2"))
OWNER_LINE = render(
    VARS["INCUS_SNAPSHOT_OWNER_LINE"],
    {"INCUS_SNAPSHOT_MARKER": VARS["INCUS_SNAPSHOT_MARKER"]},
)
GRANTED = "a" * 64
OTHER = "b" * 64
PROJECT = "home-pi"
INSTANCE = "pi"
GRANTS = [{"fingerprint": GRANTED, "project": PROJECT, "instance": INSTANCE}]
ENTITLEMENTS = (
    "can_view",
    "can_edit",
    "can_delete",
    "can_exec",
    "can_access_console",
    "can_access_files",
    "can_update_state",
    "can_manage_snapshots",
    "can_manage_backups",
    "can_connect_sftp",
    "can_create_instances",
)
OBJECTS = (
    "server:incus",
    f"project:{PROJECT}",
    "project:default",
    "project:home-other",
    f"instance:{PROJECT}/{INSTANCE}",
    f"instance:{PROJECT}/other",
    f"instance:home-other/{INSTANCE}",
    f"instance:default/{INSTANCE}",
)
VIEW = {
    (f"project:{PROJECT}", "can_view"),
    (f"instance:{PROJECT}/{INSTANCE}", "can_view"),
}


STARLARK = starlark.Globals.extended_by([starlark.LibraryExtension.StructType])
CALL = "\nauthorize(struct(Username=USERNAME, Method=METHOD, Path=PATH), OBJECT, ENTITLEMENT)\n"


def _scriptlet(template: str, grants: list):
    scope = {"INCUS_SNAPSHOT_GRANTS": grants, "INCUS_SNAPSHOT_OWNER_LINE": OWNER_LINE}
    source = render(template, scope) + CALL

    def authorize(details, entry, entitlement):
        module = starlark.Module()
        module["USERNAME"] = details.Username
        module["METHOD"] = details.Method
        module["PATH"] = details.Path
        module["OBJECT"] = entry
        module["ENTITLEMENT"] = entitlement
        parsed = starlark.parse("scriptlet", source, starlark.Dialect.standard())
        return starlark.eval(module, parsed, STARLARK)

    return authorize


SNAPSHOTS = f"/1.0/instances/{INSTANCE}/snapshots"
CREATE = SimpleNamespace(Username=GRANTED, Method="POST", Path=SNAPSHOTS)
CHANGES = {
    "delete": ("DELETE", f"{SNAPSHOTS}/s1"),
    "rename": ("POST", f"{SNAPSHOTS}/s1"),
    "edit": ("PATCH", f"{SNAPSHOTS}/s1"),
    "replace": ("PUT", f"{SNAPSHOTS}/s1"),
    "other instance": ("POST", "/1.0/instances/other/snapshots"),
}


def _check(case: unittest.TestCase, authorize, details, allowed) -> None:
    for entry in OBJECTS:
        for entitlement in ENTITLEMENTS:
            case.assertEqual(
                authorize(details, entry, entitlement),
                (entry, entitlement) in allowed,
                (details.Method, details.Path, entry, entitlement),
            )


class TestSnapshotScriptlet(unittest.TestCase):
    def test_the_scriptlet_allows_creating_snapshots_of_one_instance(self):
        _check(
            self,
            _scriptlet(TEMPLATE, GRANTS),
            CREATE,
            VIEW | {(f"instance:{PROJECT}/{INSTANCE}", "can_manage_snapshots")},
        )

    def test_no_snapshot_is_deleted_renamed_or_edited(self):
        authorize = _scriptlet(TEMPLATE, GRANTS)
        for change, (method, path) in CHANGES.items():
            with self.subTest(change=change):
                details = SimpleNamespace(Username=GRANTED, Method=method, Path=path)
                _check(self, authorize, details, VIEW)

    def test_a_scriptlet_that_allows_can_edit_fails_the_check(self):
        real = _scriptlet(TEMPLATE, GRANTS)

        def broken(details, entry, entitlement):
            return entitlement == "can_edit" or real(details, entry, entitlement)

        with self.assertRaises(AssertionError):
            _check(self, broken, CREATE, VIEW)

    def test_a_scriptlet_that_ignores_the_method_fails_the_check(self):
        real = _scriptlet(TEMPLATE, GRANTS)

        def broken(details, entry, entitlement):
            return real(CREATE, entry, entitlement)

        deleting = SimpleNamespace(
            Username=GRANTED, Method="DELETE", Path=f"{SNAPSHOTS}/s1"
        )
        with self.assertRaises(AssertionError):
            _check(self, broken, deleting, VIEW)

    def test_every_other_restricted_fingerprint_is_denied(self):
        authorize = _scriptlet(TEMPLATE, GRANTS)
        details = SimpleNamespace(Username=OTHER, Method="POST", Path=SNAPSHOTS)
        for entry in OBJECTS:
            for entitlement in ENTITLEMENTS:
                self.assertFalse(authorize(details, entry, entitlement))

    def test_no_grant_denies_everyone(self):
        authorize = _scriptlet(TEMPLATE, [])
        self.assertFalse(authorize(CREATE, f"project:{PROJECT}", "can_view"))


if __name__ == "__main__":
    unittest.main()
