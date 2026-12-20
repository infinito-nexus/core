# covers: meta/categories.yml roles/test-e2e-cli/**
from __future__ import annotations

import unittest

from utils.roles.e2e_cli import E2E_CLI_ROLE, e2e_cli_runs
from utils.roles.entity.name import entity_name

ENTITY = entity_name(E2E_CLI_ROLE)


def services(runtimes: object) -> dict[str, object]:
    return {E2E_CLI_ROLE: {ENTITY: {"required_by": {"runtimes": runtimes}}}}


class TestE2eCliRuns(unittest.TestCase):
    def test_listed_runtime_runs_the_role(self):
        self.assertTrue(e2e_cli_runs(services(["dev", "act"]), "act"))

    def test_unlisted_runtime_does_not(self):
        self.assertFalse(e2e_cli_runs(services(["dev", "act"]), "host"))

    def test_every_malformed_layer_fails_closed(self):
        for label, services_by_role in (
            ("role missing", {}),
            ("services not a mapping", {E2E_CLI_ROLE: None}),
            ("entity missing", {E2E_CLI_ROLE: {}}),
            (
                "required_by not a mapping",
                {E2E_CLI_ROLE: {ENTITY: {"required_by": []}}},
            ),
            ("runtimes missing", {E2E_CLI_ROLE: {ENTITY: {"required_by": {}}}}),
            ("runtimes null", services(None)),
        ):
            with self.subTest(label):
                self.assertFalse(e2e_cli_runs(services_by_role, "dev"))


if __name__ == "__main__":
    unittest.main()
