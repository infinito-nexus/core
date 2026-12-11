from __future__ import annotations

import json
import unittest

from utils.cache.yaml import load_yaml_any

from ._helpers import (
    ADDON_TASKS,
    ADDON_TASKS_ENTRY,
    ADMIN,
    ADMIN_IDENTITY_KEYS,
    ADMIN_KEYS,
    DUPLICATE,
    HOLDERS,
    KEYCLOAK_ID,
    MALLORY,
    OTHER_HOLDERS,
    OTHER_ID,
    OWNERS,
    PREFIXED,
    SITE_PREFIXED,
    STORE,
    STRAY_IDENTITIES,
    STRAY_KEYS,
    SUBJECT_META_KEY,
    UNBIND,
    WORDPRESS,
    _admin_subject,
    _argv,
    _foreign_identity_guard,
    _holds,
    _identity_keys,
    _identity_reads,
    _index,
    _render,
    _subject_include,
    _task_running,
)


class TestAdministratorSubjectBinding(unittest.TestCase):
    def test_every_deploy_runs_the_bind_on_the_stack_host(self):
        addon_tasks = load_yaml_any(str(ADDON_TASKS_ENTRY), default_if_missing=[])
        includes = [
            t for t in addon_tasks if t.get("include_tasks") == ADDON_TASKS.name
        ]
        self.assertEqual([t.get("when") for t in includes], ["IS_STACK_HOST | bool"])

    def test_the_administrator_is_looked_up_in_keycloak_by_its_user_name(self):
        username = _subject_include()["vars"]["keycloak_subject_username"]
        self.assertEqual(_render(username, **WORDPRESS), ADMIN)

    def test_the_keycloak_user_id_is_stored_as_the_administrators_subject(self):
        subject = _admin_subject()
        argv = _argv(_task_running("wp user meta update"), **WORDPRESS, **subject)
        update = argv.index("update")
        self.assertEqual(argv[update - 2 : update], ["user", "meta"])
        self.assertEqual(
            argv[update + 1 : update + 4], [ADMIN, SUBJECT_META_KEY, KEYCLOAK_ID]
        )


class TestExclusiveBinding(unittest.TestCase):
    def test_every_account_holding_the_id_under_any_key_is_listed(self):
        argv = _argv(_task_running(HOLDERS), **WORDPRESS, **_admin_subject())
        self.assertEqual(
            argv[argv.index("wp") : argv.index("wp") + 3], ["wp", "user", "list"]
        )
        for option in (
            "--blog_id=0",
            f"--meta_key={SUBJECT_META_KEY}",
            "--meta_compare_key=LIKE",
            f"--meta_value={KEYCLOAK_ID}",
        ):
            self.assertIn(option, argv)

    def test_the_keys_of_every_other_holder_are_listed_by_name_only(self):
        listing = _task_running(HOLDERS)
        stray_keys = _task_running(STRAY_KEYS)
        for holders, others in (
            ([{"ID": 1, "user_login": ADMIN}, *OTHER_HOLDERS], OTHER_HOLDERS),
            ([{"ID": 1, "user_login": ADMIN}], []),
            ([{"ID": 1, "user_login": ADMIN.title()}, *OTHER_HOLDERS], OTHER_HOLDERS),
        ):
            listed = {listing["register"]: {"stdout": json.dumps(holders)}}
            with self.subTest(holders=holders):
                self.assertEqual(
                    _render(stray_keys["loop"], **WORDPRESS, **listed), others
                )
        argv = _argv(stray_keys, item=MALLORY, **WORDPRESS)
        self.assertEqual(
            argv[argv.index("meta") + 1 : argv.index("meta") + 3], ["list", "7"]
        )
        self.assertIn("--fields=meta_key", argv)

    def test_only_subject_identity_keys_of_a_holder_are_read(self):
        stray_keys = _task_running(STRAY_KEYS)
        stray_identities = _task_running(STRAY_IDENTITIES)
        self.assertEqual(
            stray_identities["loop"], "{{ " + stray_keys["register"] + ".results }}"
        )
        keys = [
            "session_tokens",
            "openid-connect-generic-last-token-response",
            SITE_PREFIXED,
        ]
        item = {"item": MALLORY, "stdout": json.dumps([{"meta_key": k} for k in keys])}
        argv = _argv(stray_identities, item=item, **WORDPRESS)
        self.assertIn(f"--keys={SUBJECT_META_KEY},{SITE_PREFIXED}", argv)
        self.assertIn("--fields=meta_key,meta_value", argv)

    def test_the_id_is_removed_under_exactly_the_key_that_holds_it(self):
        stray_identities = _task_running(STRAY_IDENTITIES)
        unbind = _task_running(UNBIND)
        results = [
            {
                "item": {"item": MALLORY},
                "stdout": json.dumps(
                    [
                        {"meta_key": SUBJECT_META_KEY, "meta_value": KEYCLOAK_ID},
                        {"meta_key": PREFIXED, "meta_value": OTHER_ID},
                    ]
                ),
            },
            {
                "item": {"item": DUPLICATE},
                "stdout": json.dumps(
                    [{"meta_key": SITE_PREFIXED, "meta_value": KEYCLOAK_ID}]
                ),
            },
        ]
        read = {stray_identities["register"]: {"results": results}}
        pairs = _render(unbind["loop"], **read, **_admin_subject())
        self.assertEqual(
            [(p["ID"], p["meta_key"]) for p in pairs],
            [(7, SUBJECT_META_KEY), (9, SITE_PREFIXED)],
        )
        for pair in pairs:
            argv = _argv(unbind, item=pair, **WORDPRESS, **_admin_subject())
            delete = argv.index("delete")
            self.assertEqual(
                argv[delete + 1 : delete + 4],
                [str(pair["ID"]), pair["meta_key"], KEYCLOAK_ID],
            )
            self.assertEqual(
                _render(unbind["loop_control"]["label"], item=pair),
                f"{pair['user_login']} {pair['meta_key']}",
            )
        self.assertIs(unbind["changed_when"], True)

    def test_the_run_fails_unless_only_the_administrator_holds_the_id(self):
        check = _task_running(OWNERS)
        argv = _argv(check, **WORDPRESS, **_admin_subject())
        for option in (
            "--blog_id=0",
            f"--meta_key={SUBJECT_META_KEY}",
            "--meta_compare_key=LIKE",
            f"--meta_value={KEYCLOAK_ID}",
        ):
            self.assertIn(option, argv)
        for rc, owners, fails in (
            (0, [ADMIN], False),
            (0, [ADMIN.title()], False),
            (0, [ADMIN, "mallory"], True),
            (0, [], True),
            (1, [ADMIN], True),
        ):
            result = {
                "rc": rc,
                "stdout": json.dumps([{"user_login": o} for o in owners]),
            }
            with self.subTest(rc=rc, owners=owners):
                self.assertIs(
                    _holds(
                        check["failed_when"],
                        WORDPRESS_ADMIN_USER=ADMIN,
                        **{check["register"]: result},
                    ),
                    fails,
                )


class TestAdministratorCarriesNoForeignIdentity(unittest.TestCase):
    def _keys_read(self, admin_keys: list[str]) -> list[str]:
        identity_keys = {ADMIN_IDENTITY_KEYS: _identity_keys(admin_keys)}
        read = []
        for check in _identity_reads():
            argv = _argv(check, **WORDPRESS, **identity_keys)
            keys = [a for a in argv if a.startswith("--keys=")]
            self.assertEqual(len(keys), 1)
            self.assertIn("--fields=meta_key,meta_value", argv)
            read.append(keys[0].removeprefix("--keys=").split(","))
        self.assertEqual(read[0], read[1])
        return read[0]

    def _guard(self, rows: list[tuple[str, str]]) -> tuple[bool, str]:
        prior, _ = _identity_reads()
        guard = _foreign_identity_guard()
        variables = {
            **WORDPRESS,
            **_admin_subject(),
            prior["register"]: {
                "rc": 0,
                "stdout": json.dumps(
                    [{"meta_key": k, "meta_value": v} for k, v in rows]
                ),
            },
        }
        variables.update(
            {name: _render(value, **variables) for name, value in guard["vars"].items()}
        )
        check = guard["ansible.builtin.assert"]
        passes = all(_holds(c, **variables) for c in check["that"])
        return passes, _render(check["fail_msg"], **variables)

    def test_the_identities_are_checked_after_the_keys_and_before_the_bind(self):
        prior, verified = _identity_reads()
        self.assertLess(_index(_task_running(ADMIN_KEYS)), _index(prior))
        self.assertLess(_index(prior), _index(_foreign_identity_guard()))
        self.assertLess(_index(_foreign_identity_guard()), _index(_task_running(STORE)))
        self.assertLess(_index(_task_running(STORE)), _index(verified))

    def test_a_foreign_global_identity_stops_the_deploy_before_the_bind(self):
        passes, message = self._guard([(SUBJECT_META_KEY, OTHER_ID)])
        self.assertIs(passes, False)
        self.assertIn(f"under {SUBJECT_META_KEY},", message)
        self.assertIn(f"wp user meta delete {ADMIN} <key>", message)
        self.assertNotIn(OTHER_ID, message)

    def test_every_foreign_key_is_named_without_its_value(self):
        passes, message = self._guard(
            [
                (SUBJECT_META_KEY, KEYCLOAK_ID),
                (PREFIXED, OTHER_ID),
                (SITE_PREFIXED, OTHER_ID),
            ]
        )
        self.assertIs(passes, False)
        self.assertIn(f"under {PREFIXED}, {SITE_PREFIXED},", message)
        self.assertNotIn(OTHER_ID, message)

    def test_an_absent_or_equal_identity_lets_the_bind_run(self):
        for rows in (
            [],
            [(SUBJECT_META_KEY, KEYCLOAK_ID)],
            [(SUBJECT_META_KEY, KEYCLOAK_ID), (PREFIXED, KEYCLOAK_ID)],
        ):
            with self.subTest(rows=rows):
                self.assertIs(self._guard(rows)[0], True)

    def test_only_subject_identity_keys_are_read_and_the_global_one_always(self):
        listing = _task_running(ADMIN_KEYS)
        self.assertIn("--fields=meta_key", _argv(listing, **WORDPRESS))
        for admin_keys, read in (
            (
                [
                    "session_tokens",
                    "openid-connect-generic-last-token-response",
                    SUBJECT_META_KEY,
                    PREFIXED,
                    SITE_PREFIXED,
                ],
                [SUBJECT_META_KEY, PREFIXED, SITE_PREFIXED],
            ),
            (["session_tokens"], [SUBJECT_META_KEY]),
            ([PREFIXED], [SUBJECT_META_KEY, PREFIXED]),
        ):
            with self.subTest(admin_keys=admin_keys):
                self.assertEqual(self._keys_read(admin_keys), read)

    def test_the_run_fails_unless_every_identity_on_the_administrator_is_its_id(self):
        _, check = _identity_reads()
        for rc, rows, fails in (
            (0, [(SUBJECT_META_KEY, KEYCLOAK_ID)], False),
            (0, [(SUBJECT_META_KEY, KEYCLOAK_ID), (PREFIXED, KEYCLOAK_ID)], False),
            (0, [(SUBJECT_META_KEY, KEYCLOAK_ID), (PREFIXED, OTHER_ID)], True),
            (0, [(SUBJECT_META_KEY, KEYCLOAK_ID), (SITE_PREFIXED, OTHER_ID)], True),
            (0, [(PREFIXED, KEYCLOAK_ID)], True),
            (0, [(SUBJECT_META_KEY, OTHER_ID)], True),
            (0, [], True),
            (1, [(SUBJECT_META_KEY, KEYCLOAK_ID)], True),
        ):
            result = {
                "rc": rc,
                "stdout": json.dumps(
                    [{"meta_key": k, "meta_value": v} for k, v in rows]
                ),
            }
            with self.subTest(rc=rc, rows=rows):
                self.assertIs(
                    _holds(
                        check["failed_when"],
                        **_admin_subject(),
                        **{check["register"]: result},
                    ),
                    fails,
                )


if __name__ == "__main__":
    unittest.main()
