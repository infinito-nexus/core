"""Unit tests for ``roles/web-app-n8n/files/python/provision/sellbird.py``."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import importlib.util
import io
import json
import textwrap
import unittest

from utils.cache.files import read_text

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles/web-app-n8n"
SCRIPT = ROLE / "files/python/provision/sellbird.py"
SEED = "s" * 64
USERS = {
    "alice": {
        "generation": 1,
        "crm_users": {"espocrm": "e-alice", "suitecrm": "s-alice"},
    },
    "bob": {"generation": 2, "crm_users": {"espocrm": "e-bob"}},
}
E2E = {
    "name": "infinito-e2e",
    "secret": "e" * 64,
    "bearer": "f" * 64,
    "crm_users": {"espocrm": "e-test"},
}
MODULES = {
    "bridge": read_text(str(ROLE / "files/python/sellbird/bridge.py")),
    "optout": read_text(str(ROLE / "files/python/sellbird/optout.py")),
}
CREDENTIAL = {"id": "c1", "name": "infinito:sellbird-espocrm"}


def _load():
    spec = importlib.util.spec_from_file_location("provision_sellbird", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


sellbird = _load()


def template(crm):
    return json.loads(read_text(str(ROLE / f"files/workflows/sellbird-{crm}.json")))


def run_node(code, items):
    """
    Args:
        code: Python Code node source, a function body that returns the output items.
        items: the node input bound to ``_items``.

    Returns:
        The items the node returns.
    """
    namespace: dict = {}
    exec("def _node(_items):\n" + textwrap.indent(code, "    "), namespace)
    return namespace["_node"](items)


class TestCredentials(unittest.TestCase):
    def test_credentials_differ_per_user_purpose_and_generation(self) -> None:
        values = {
            sellbird.derive(SEED, user, purpose, generation)
            for user in ("alice", "bob")
            for purpose in sellbird.PURPOSES
            for generation in (1, 2)
        }
        self.assertEqual(len(values), 8)

    def test_an_empty_seed_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            sellbird.derive("", "alice", "webhook_secret", 1)

    def test_the_operator_mode_prints_what_the_bridge_expects(self) -> None:
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            sellbird.print_credentials(
                ["--user", "bob", "--generation", "2"], io.StringIO(SEED + "\n")
            )
        printed = dict(line.split(": ", 1) for line in stdout.getvalue().splitlines())
        config = sellbird.bridge_config(SEED, USERS, "espocrm", 30, E2E)
        self.assertEqual(printed["webhook_secret"], config["users"]["bob"]["secret"])
        self.assertEqual(
            hashlib.sha256(printed["bridge_bearer"].encode()).hexdigest(),
            config["bearers"]["bob"],
        )


class TestBridgeConfig(unittest.TestCase):
    def test_users_without_a_crm_user_are_left_out(self) -> None:
        config = sellbird.bridge_config(SEED, USERS, "suitecrm", 30, E2E)
        self.assertEqual(sorted(config["users"]), ["alice"])
        self.assertEqual(sorted(config["bearers"]), ["alice"])
        self.assertEqual(config["users"]["alice"]["crm_user"], "s-alice")

    def test_the_test_identity_joins_only_crms_it_is_mapped_to(self) -> None:
        espocrm = sellbird.bridge_config(SEED, USERS, "espocrm", 30, E2E)
        self.assertEqual(
            espocrm["users"]["infinito-e2e"],
            {"secret": E2E["secret"], "crm_user": "e-test"},
        )
        self.assertEqual(
            espocrm["bearers"]["infinito-e2e"],
            hashlib.sha256(E2E["bearer"].encode()).hexdigest(),
        )
        suitecrm = sellbird.bridge_config(SEED, USERS, "suitecrm", 30, E2E)
        self.assertNotIn("infinito-e2e", suitecrm["users"])

    def test_a_bridge_user_named_like_the_test_identity_is_refused(self) -> None:
        users = {**USERS, "infinito-e2e": USERS["alice"]}
        with self.assertRaises(ValueError):
            sellbird.bridge_config(SEED, users, "espocrm", 30, E2E)

    def test_bearers_are_stored_as_digests_only(self) -> None:
        config = sellbird.bridge_config(SEED, USERS, "espocrm", 30, E2E)
        bearer = sellbird.derive(SEED, "alice", "bridge_bearer", 1)
        self.assertNotIn(bearer, json.dumps(config))


class TestCompose(unittest.TestCase):
    def _workflow(self, crm):
        config = sellbird.bridge_config(SEED, USERS, crm, 30, E2E)
        return sellbird.compose(
            template(crm), MODULES, config, "https://crm.example.test/", CREDENTIAL
        )

    def test_each_workflow_carries_its_ownership_marker(self) -> None:
        for crm in ("espocrm", "suitecrm"):
            with self.subTest(crm=crm):
                self.assertEqual(
                    self._workflow(crm)["name"], f"infinito:sellbird-{crm}"
                )

    def test_no_placeholder_survives_and_http_nodes_get_the_credential(self) -> None:
        for crm in ("espocrm", "suitecrm"):
            with self.subTest(crm=crm):
                workflow = self._workflow(crm)
                text = json.dumps(workflow)
                for token in [*sellbird.PLACEHOLDERS, sellbird.CRM_BASE_PLACEHOLDER]:
                    self.assertNotIn(token, text)
                self.assertNotIn("crm.example.test//", text)
                http = [
                    node
                    for node in workflow["nodes"]
                    if node["type"] == sellbird.HTTP_REQUEST_TYPE
                ]
                self.assertEqual(len(http), 2)
                for node in http:
                    self.assertEqual(list(node["credentials"].values()), [CREDENTIAL])

    def test_the_composed_verify_node_rejects_an_unsigned_post(self) -> None:
        workflow = self._workflow("espocrm")
        code = next(node for node in workflow["nodes"] if node["name"] == "Verify")[
            "parameters"
        ]["pythonCode"]
        request = {
            "headers": {"sellbird-delivery": "d-1"},
            "body_b64": base64.b64encode(b'{"type": "lead.created"}').decode(),
            "now": 1_800_000_000,
            "state": {},
        }
        out = run_node(code, [{"json": request}])
        self.assertEqual(out[0]["json"]["status"], 401)

    def test_the_composed_authorize_node_refuses_a_missing_bearer(self) -> None:
        workflow = self._workflow("suitecrm")
        code = next(node for node in workflow["nodes"] if node["name"] == "Authorize")[
            "parameters"
        ]["pythonCode"]
        self.assertEqual(
            run_node(code, [{"json": {"headers": {}}}]), [{"json": {"status": 401}}]
        )


if __name__ == "__main__":
    unittest.main()
