from __future__ import annotations

import importlib
import re
import unittest

from utils.cache.yaml import load_yaml_any

_unit = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.test_fixture_commit"
)
COMMIT = _unit.COMMIT
PROVISION_MODULE = _unit.PROVISION_MODULE
INVENTORY_VAR = _unit.INVENTORY_VAR
COMMIT_FACT = _unit.COMMIT_FACT
fixture_scope = _unit.fixture_scope

LITERAL = re.compile(r"'[^']*'|\"[^\"]*\"")
REFERENCE = re.compile(r"(?<![.\w])([A-Za-z_]\w*)((?:\.[A-Za-z_]\w*)*)")
ONE_WAY = re.compile(r"[A-Za-z_][\w.]*\s*\|\s*ssh_public_key\b")
DIGEST = re.compile(r"\|\s*hash\('sha256'\)\s*\}\}\s*$")
CREDENTIAL_READ = re.compile(
    r"secrets\.credentials|lookup\('users'[^)]*\)\.password|vault_password|repository\.key"
)


def _tasks(node):
    if isinstance(node, list):
        for item in node:
            yield from _tasks(item)
    elif isinstance(node, dict):
        yield node
        for key in ("block", "rescue", "always"):
            yield from _tasks(node.get(key))


def committed_values(commit_tasks):
    """Args:
    commit_tasks: the parsed ``tasks/utils/project/fixture/commit.yml``.

    Returns:
        The raw argv of the provision call, whose inputs end up in the
        provisioned inventory, every list the commit writes into that
        inventory and every value the commit fact collects.
    """
    found = []
    for task in _tasks(commit_tasks):
        argv = (task.get("ansible.builtin.command") or {}).get("argv") or []
        if PROVISION_MODULE in argv:
            found.extend(argv)
        dest = str((task.get("ansible.builtin.copy") or {}).get("dest", ""))
        if dest.startswith(f"{{{{ [{INVENTORY_VAR},"):
            found.append(task.get("loop"))
        fact = (task.get("ansible.builtin.set_fact") or {}).get(COMMIT_FACT)
        if fact is not None:
            found.append(fact)
    return found


def _resolve(name, attributes, scope):
    value = scope[name]
    for attribute in attributes:
        if not isinstance(value, dict) or attribute not in value:
            return value
        value = value[attribute]
    return value


def credential_reads(raw, scope):
    """Args:
    raw: a committed value as the role declares it, before templating.
    scope: as ``fixture_scope`` returns it.

    Returns:
        The raw text of the value and of everything it reads, transitively,
        that reads a credential; a public key derived by ``ssh_public_key``
        and an expression that ends in a sha256 digest count as no read.
    """
    found, pending, seen = [], [raw], set()
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            pending.extend(value.values())
            continue
        if isinstance(value, list):
            pending.extend(value)
            continue
        text = str(value)
        if DIGEST.search(text):
            continue
        text = ONE_WAY.sub("", text)
        if CREDENTIAL_READ.search(text):
            found.append(text)
        for name, path in REFERENCE.findall(LITERAL.sub("", text)):
            key = name + path
            if name in scope and key not in seen:
                seen.add(key)
                pending.append(_resolve(name, path.split(".")[1:], scope))
    return found


class TestFixtureCommit(unittest.TestCase):
    def setUp(self):
        self.scope = fixture_scope()
        self.commit = load_yaml_any(str(COMMIT))

    def test_the_fixture_commits_no_live_credential(self):
        values = committed_values(self.commit)
        self.assertTrue(values)
        self.assertEqual(
            [read for value in values for read in credential_reads(value, self.scope)],
            [],
        )

    def test_a_planted_credential_in_the_inventory_vars_is_caught(self):
        for planted in (
            "{{ SEMAPHORE_DEPLOY_PRIVATE_KEY }}",
            "{{ lookup('users', 'platform_administrator').password }}",
            "{{ SEMAPHORE_DEPLOY_VAULT_PASSWORD }}",
            "{{ lookup('config', 'web-app-keycloak', 'secrets.credentials.administrator_password') }}",
        ):
            with self.subTest(planted=planted):
                scope = {
                    **self.scope,
                    "SEMAPHORE_DEPLOY_FIXTURE_VARS": {
                        **self.scope["SEMAPHORE_DEPLOY_FIXTURE_VARS"],
                        "planted": planted,
                    },
                }
                values = committed_values(self.commit)
                self.assertNotEqual(
                    [
                        read
                        for value in values
                        for read in credential_reads(value, scope)
                    ],
                    [],
                )

    def test_a_public_key_without_its_derivation_is_caught(self):
        scope = {
            **self.scope,
            "SEMAPHORE_DEPLOY_FIXTURE_PUBLIC_KEY": "{{ SEMAPHORE_DEPLOY_PRIVATE_KEY }}",
        }
        self.assertNotEqual(
            credential_reads("{{ SEMAPHORE_DEPLOY_FIXTURE_VARS | to_json }}", scope), []
        )

    def test_an_openbao_reference_commits_no_credential(self):
        scope = {
            **self.scope,
            "SEMAPHORE_DEPLOY_FIXTURE_VARS": {
                **self.scope["SEMAPHORE_DEPLOY_FIXTURE_VARS"],
                "applications": {
                    "web-app-keycloak": {
                        "secrets": {
                            "credentials": {
                                "administrator_password": {
                                    "openbao": "platform/fixture/web-app-keycloak#administrator_password"
                                }
                            }
                        }
                    }
                },
            },
        }
        self.assertEqual(
            credential_reads("{{ SEMAPHORE_DEPLOY_FIXTURE_VARS | to_json }}", scope), []
        )


if __name__ == "__main__":
    unittest.main()
