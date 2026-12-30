from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

OIDC_TASKS = PROJECT_ROOT / "roles/web-app-openbao/tasks/utils/oidc.yml"
LIFETIMES = ("OPENBAO_OIDC_TOKEN_TTL", "OPENBAO_OIDC_TOKEN_MAX_TTL")
VALID = {"OPENBAO_OIDC_TOKEN_TTL": 1800, "OPENBAO_OIDC_TOKEN_MAX_TTL": 36000}
PROBES = (
    (1800, True),
    (36000, True),
    (0, False),
    (-1, False),
    ("thirty minutes", False),
    (True, False),
)
NO_GUARD = "no assert guards the OIDC token lifetimes before the role write"
COERCED = "the OIDC role write coerces a lifetime with | int"


def environment() -> Environment:
    return Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )


def accepts(checks: list, values: dict) -> bool:
    try:
        return all(check(**values) for check in checks)
    except TypeError:
        return False


def guard_findings(source: str) -> list[str]:
    """
    Args:
        source: the text of ``tasks/utils/oidc.yml``.

    Returns:
        Every lifetime the guard before the OIDC role write lets through
        although OpenBao would fall back to its default for it, every valid one
        it refuses, and a role write that coerces a lifetime instead.
    """
    tasks = load_yaml_str(source)
    write = next(
        index
        for index, task in enumerate(tasks)
        if "auth/oidc/role/" in str(task.get("ansible.builtin.shell", ""))
    )
    found = [COERCED] if "| int" in str(tasks[write]["ansible.builtin.shell"]) else []
    guard = next(
        (
            task
            for task in tasks[:write]
            if LIFETIMES[0] in str(task.get("ansible.builtin.assert"))
        ),
        None,
    )
    if guard is None:
        return [*found, NO_GUARD]
    checks = [
        environment().compile_expression(that)
        for that in guard["ansible.builtin.assert"]["that"]
    ]
    found.extend(
        f"{name} {value!r} is {'refused' if valid else 'accepted'}"
        for name in LIFETIMES
        for value, valid in PROBES
        if accepts(checks, {**VALID, name: value}) != valid
    )
    return found


class TestOidcTokenTtl(unittest.TestCase):
    def test_a_lifetime_of_zero_or_no_whole_number_fails_the_deploy(self):
        self.assertEqual(guard_findings(read_text(str(OIDC_TASKS))), [])

    def test_control_a_guard_without_a_lower_bound_lets_zero_through(self):
        source = read_text(str(OIDC_TASKS)).replace(
            "      - OPENBAO_OIDC_TOKEN_TTL >= 1\n", ""
        )
        self.assertEqual(
            guard_findings(source),
            [
                "OPENBAO_OIDC_TOKEN_TTL 0 is accepted",
                "OPENBAO_OIDC_TOKEN_TTL -1 is accepted",
            ],
        )

    def test_control_a_missing_guard_or_a_coerced_lifetime_is_caught(self):
        source = read_text(str(OIDC_TASKS))
        self.assertEqual(
            guard_findings(source.replace(LIFETIMES[0], "OPENBAO_OTHER_TTL")),
            [NO_GUARD],
        )
        self.assertEqual(
            guard_findings(
                source.replace(
                    "token_ttl={{ OPENBAO_OIDC_TOKEN_TTL }}s",
                    "token_ttl={{ OPENBAO_OIDC_TOKEN_TTL | int }}s",
                )
            ),
            [COERCED],
        )


if __name__ == "__main__":
    unittest.main()
