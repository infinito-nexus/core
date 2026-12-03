from __future__ import annotations

import unittest
from types import SimpleNamespace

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
ALLOWED = {
    (f"project:{PROJECT}", "can_view"),
    (f"instance:{PROJECT}/{INSTANCE}", "can_view"),
    (f"instance:{PROJECT}/{INSTANCE}", "can_manage_snapshots"),
}


def _authorize_starlark_as_python(template: str, grants: list = GRANTS):
    namespace: dict = {}
    scope = {"INCUS_SNAPSHOT_GRANTS": grants, "INCUS_SNAPSHOT_OWNER_LINE": OWNER_LINE}
    exec(compile(render(template, scope), "scriptlet", "exec"), namespace)
    return namespace["authorize"]


def _check(case: unittest.TestCase, authorize) -> None:
    details = SimpleNamespace(Username=GRANTED)
    for entry in OBJECTS:
        for entitlement in ENTITLEMENTS:
            case.assertEqual(
                authorize(details, entry, entitlement),
                (entry, entitlement) in ALLOWED,
                (entry, entitlement),
            )


class TestSnapshotScriptlet(unittest.TestCase):
    def test_the_scriptlet_allows_snapshots_of_one_instance(self):
        _check(self, _authorize_starlark_as_python(TEMPLATE))

    def test_a_scriptlet_that_allows_can_edit_fails_the_check(self):
        real = _authorize_starlark_as_python(TEMPLATE)

        def broken(details, entry, entitlement):
            return entitlement == "can_edit" or real(details, entry, entitlement)

        with self.assertRaises(AssertionError):
            _check(self, broken)

    def test_every_other_restricted_fingerprint_is_denied(self):
        authorize = _authorize_starlark_as_python(TEMPLATE)
        details = SimpleNamespace(Username=OTHER)
        for entry in OBJECTS:
            for entitlement in ENTITLEMENTS:
                self.assertFalse(authorize(details, entry, entitlement))

    def test_no_grant_denies_everyone(self):
        authorize = _authorize_starlark_as_python(TEMPLATE, [])
        details = SimpleNamespace(Username=GRANTED)
        self.assertFalse(authorize(details, f"project:{PROJECT}", "can_view"))


if __name__ == "__main__":
    unittest.main()
