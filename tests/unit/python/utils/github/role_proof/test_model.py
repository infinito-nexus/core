# covers: utils/github/role_proof/model.py
from __future__ import annotations

import json
import unittest
from dataclasses import replace

from utils.github.role_proof.model import (
    MAX_ROLES,
    MAX_RUNS,
    MAX_SKIPS,
    MAX_TEXT,
    PARTIAL,
    PASSED,
    ProofError,
    dumped,
    parsed,
)

from ._samples import BROWSER, browser, cli, proof, role, row

PROOF = proof(
    row("web-app-taiga", mode="swarm", network="tor", tunnel=True, variant="0,2"),
    role(
        "web-app-taiga",
        replace(browser(passed=3, flaky=1), network="tor", variant=2),
        replace(BROWSER, retried=True, variant=None, counts=None),
    ),
    role("svc-db-mariadb", cli(PASSED), cli(PARTIAL, "SKIP no write")),
    role("test-e2e-cli"),
)


def changed(path, value):
    data = json.loads(dumped(PROOF))
    target = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    return json.dumps(data)


class TestParsed(unittest.TestCase):
    def assert_refused(self, cases):
        for name, (path, value) in cases.items():
            with self.subTest(name), self.assertRaises(ProofError):
                parsed(changed(path, value))

    def test_what_a_row_writes_is_read_back_unchanged(self):
        self.assertEqual(parsed(dumped(PROOF)), PROOF)

    def test_the_row_refuses_what_no_job_writes(self):
        cases = {
            "another schema": (("schema",), 2),
            "a boolean schema": (("schema",), True),
            "a short commit": (("commit",), "abc"),
            "a commit with a line break": (("commit",), "a" * 40 + "\n"),
            "a long label": (("label",), "x" * (MAX_TEXT + 1)),
            "a label that is no text": (("label",), 5),
            "a role with a pipe": (("row", "role"), "web-app-taiga | ✅"),
            "a role with a line break": (("roles", 0, "role"), "web-app-taiga\n"),
            "a role that is a link": (("roles", 0, "role"), "[x](https://evil.test)"),
            "an endless role": (("roles", 0, "role"), "web-" + "a" * 100),
            "a variant with text": (("row", "variant"), "0 <b>"),
            "a variant in foreign digits": (("row", "variant"), "\u0664"),
            "an unknown mode": (("row", "mode"), "<img src=x>"),
            "an unknown network": (("row", "network"), "@everyone"),
            "a tunnel that is text": (("row", "tunnel"), "true"),
            "an unknown distribution": (("row", "distribution"), "`"),
            "an unknown filesystem": (("row", "filesystem"), ""),
            "an unknown architecture": (("row", "architecture"), None),
            "a field too many": (("note",), "hello"),
        }
        self.assert_refused(cases)

    def test_the_roles_refuse_what_no_test_writes(self):
        taiga = ("roles", 0, "browser", 0)
        mariadb = ("roles", 1, "cli", 1)
        cases = {
            "an unknown browser network": ((*taiga, "network"), "| a |"),
            "a browser variant that is text": ((*taiga, "variant"), "0 | <b>"),
            "an unknown pass": ((*taiga, "deploy_pass"), "final"),
            "a retry that is a number": ((*taiga, "retried"), 1),
            "a negative count": ((*taiga, "counts", "failed"), -1),
            "a huge count": ((*taiga, "counts", "passed"), 10**9),
            "a count that is text": ((*taiga, "counts", "passed"), "3"),
            "a count that is true": ((*taiga, "counts", "passed"), True),
            "a broken count": ((*taiga, "counts", "passed"), 1.5),
            "an unknown result": ((*mariadb, "result"), "success"),
            "a passed test with a SKIP line": ((*mariadb, "result"), PASSED),
            "a skip without a SKIP line": ((*mariadb, "skips"), []),
            "a SKIP line that is free text": ((*mariadb, "skips"), ["Approved."]),
            "a SKIP line no row cleaned": (
                (*mariadb, "skips"),
                ["SKIP login with hunter2"],
            ),
            "a SKIP line that is a number": ((*mariadb, "skips"), [5]),
            "too many SKIP lines": ((*mariadb, "skips"), ["SKIP"] * (MAX_SKIPS + 1)),
            "too many runs": (
                ("roles", 1, "cli"),
                json.loads(dumped(PROOF))["roles"][1]["cli"] * MAX_RUNS,
            ),
            "too many roles": (("roles",), [{}] * (MAX_ROLES + 1)),
            "roles that are no list": (("roles",), {}),
        }
        self.assert_refused(cases)

    def test_a_missing_field_and_a_role_named_twice_are_refused(self):
        data = json.loads(dumped(PROOF))
        with self.subTest("twice"), self.assertRaises(ProofError):
            parsed(json.dumps({**data, "roles": data["roles"] * 2}))
        del data["commit"]
        with self.subTest("missing"), self.assertRaises(ProofError):
            parsed(json.dumps(data))

    def test_text_that_is_no_json_object_is_refused(self):
        for text in ("", "{", "[]", "null", "[" * 100_000, "9" * 5_000):
            with self.subTest(text[:5]), self.assertRaises(ProofError):
                parsed(text)


if __name__ == "__main__":
    unittest.main()
