from __future__ import annotations

import ast
import json
import re
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLES = PROJECT_ROOT / "roles"
CREDENTIALS = ROLES / "web-app-semaphore/files/opentofu/credentials.json"
PROVIDER_SOURCES = {
    "credentials.json": CREDENTIALS,
    "project.py": ROLES / "web-app-semaphore/files/python/project.py",
    "openbao vars": ROLES / "web-app-openbao" / ROLE_FILE_VARS_MAIN,
    "test-provision.js": ROLES
    / "web-app-semaphore/tests/e2e/playwright/test-provision.js",
}
SPEC_PROVIDERS = re.compile(r"^const ALL_PROVIDERS = (\[[^\]\n]*\]);$", re.MULTILINE)
PLANTED_PROVIDER = {
    "project.py": ('"proxmox", "scs")', '"proxmox", "scs", "aws")'),
    "openbao vars": (
        "OPENBAO_PROVISION_SECRETS:\n",
        "OPENBAO_PROVISION_SECRETS:\n  aws:\n    platform: []\n    workspace: []\n",
    ),
    "test-provision.js": ('"incus"];', '"incus", "aws"];'),
}


def module_literal(source, name):
    """Args:
        source: a Python module's text.
        name: a module-level constant assigned a literal.

    Returns:
        The value of that literal.
    """
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name
            for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(f"the module assigns no {name}")


def provider_tables(paths):
    """Args:
        paths: per name of :data:`PROVIDER_SOURCES`, the file to read.

    Returns:
        Per source, the sorted providers it names: the runner's credentials,
        the templates ``workspace apply`` creates, the provider roles OpenBao
        writes and the providers the Playwright spec probes.
    """
    spec = SPEC_PROVIDERS.search(read_text(str(paths["test-provision.js"])))
    variables = load_yaml_any(str(paths["openbao vars"]))
    return {
        "credentials.json": sorted(
            json.loads(read_text(str(paths["credentials.json"])))["providers"]
        ),
        "project.py": sorted(
            module_literal(read_text(str(paths["project.py"])), "PROVISION_PROVIDERS")
        ),
        "openbao vars": sorted(variables["OPENBAO_PROVISION_SECRETS"]),
        "test-provision.js": sorted(json.loads(spec.group(1))) if spec else [],
    }


def table_findings(tables):
    """Args:
        tables: the result of :func:`provider_tables`.

    Returns:
        One finding per source whose providers differ from ``credentials.json``,
        the one source the runner reads.
    """
    own = tables["credentials.json"]
    return [
        f"{source} names {names}" for source, names in tables.items() if names != own
    ]


class ProviderTableTests(unittest.TestCase):
    def test_every_provider_list_names_the_providers_of_credentials_json(self):
        self.assertEqual(table_findings(provider_tables(PROVIDER_SOURCES)), [])

    def test_negative_control_a_provider_one_copy_adds_is_found(self):
        widened = sorted(
            [*provider_tables(PROVIDER_SOURCES)["credentials.json"], "aws"]
        )
        for source, (old, new) in PLANTED_PROVIDER.items():
            with (
                self.subTest(source=source),
                tempfile.TemporaryDirectory() as directory,
            ):
                paths = {}
                for name, path in PROVIDER_SOURCES.items():
                    target = Path(directory) / path.name
                    text = read_text(str(path))
                    if name == source:
                        self.assertIn(old, text)
                        text = text.replace(old, new, 1)
                    target.write_text(text, encoding="utf-8")
                    paths[name] = target
                self.assertEqual(
                    table_findings(provider_tables(paths)),
                    [f"{source} names {widened}"],
                )


if __name__ == "__main__":
    unittest.main()
