from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
TLS_VARS = PROJECT_ROOT / "group_vars" / "all" / "02_tls.yml"
APPLICATION_ID = "web-app-semaphore"


def rendered(expression, injected):
    """Args:
    expression: a Jinja expression of a CA file.
    injected: what ``lookup('ca_injected', application_id)`` answers.

    Returns:
        The path the expression names on a self-signed deploy.
    """
    tls = load_yaml_any(str(TLS_VARS))
    engine = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
    selfsigned = engine.from_string(tls["CA_TRUST_CERT_CONTAINER_SELFSIGNED"]).render(
        CA_TRUST=tls["CA_TRUST"], TLS_MODE="self_signed"
    )
    return engine.from_string(expression).render(
        CA_TRUST=tls["CA_TRUST"],
        CA_TRUST_CERT_CONTAINER_SELFSIGNED=selfsigned,
        application_id=APPLICATION_ID,
        lookup=lambda name, application_id: (
            name == "ca_injected" and application_id == APPLICATION_ID and injected
        ),
    )


def ca_findings(path, injected):
    """Args:
    path: the CA file the Workspaces project hands its tasks.
    injected: whether the deploy mounts the CA into the runner.

    Returns:
        One message when the path is not the CA file the injection mounts.
    """
    mounted = load_yaml_any(str(TLS_VARS))["CA_TRUST"]["inject_cert_container"]
    expected = mounted if injected else ""
    if path != expected:
        return [f"BAO_CACERT names {path!r}, the runner holds {expected!r}"]
    return []


class TestWorkspaceCaFile(unittest.TestCase):
    def setUp(self):
        variables = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
        self.expression = variables["SEMAPHORE_WORKSPACES_VARIABLES"]["BAO_CACERT"]

    def test_the_tasks_get_the_mounted_ca(self):
        self.assertEqual(ca_findings(rendered(self.expression, True), True), [])

    def test_no_ca_without_injection(self):
        self.assertEqual(ca_findings(rendered(self.expression, False), False), [])

    def test_negative_control_the_trust_store_copy_is_reported(self):
        old = "{{ CA_TRUST_CERT_CONTAINER_SELFSIGNED }}"
        self.assertEqual(len(ca_findings(rendered(old, True), True)), 1)


if __name__ == "__main__":
    unittest.main()
