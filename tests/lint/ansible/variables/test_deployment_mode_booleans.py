"""The deployment mode is asked by name, not compared to a string.

``IS_COMPOSE_MODE``, ``IS_SWARM_MODE`` and ``IS_KUBERNETES_MODE`` say what the
comparison meant, and they say it once. Spelling the mode out against a quoted literal writes the
same predicate in a hundred places: a new mode, a renamed value or an
inverted default then has to be chased through all of them.

All are real booleans under this Ansible, so a template writes
``{% if IS_SWARM_MODE %}`` without a ``| bool``.

Only ``group_vars/all/18_swarm.yml`` may compare, because that is where
they are defined.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.files import iter_non_ignored_files, read_text
from utils.cache.yaml import load_yaml
from utils.modes import STACK_MODES

from . import PROJECT_ROOT

DEFINITION = Path("group_vars/all/18_swarm.yml")
SUFFIXES = {".yml", ".yaml", ".j2", ".py", ".sh", ".tmpl"}
COMPARISON = re.compile(
    rf"DEPLOYMENT_MODE\s*[!=]=\s*['\"](?P<mode>{'|'.join(STACK_MODES)})['\"]"
)
BOOLEANS = {mode: f"IS_{mode.upper()}_MODE" for mode in STACK_MODES}


def mode_booleans(mode: str) -> dict[str, object]:
    """
    Args:
        mode: the ``DEPLOYMENT_MODE`` the definition sees.

    Returns:
        Each mode boolean as the definition renders it.
    """
    definition = load_yaml(str(PROJECT_ROOT / DEFINITION))
    templar = Templar(loader=DataLoader(), variables={"DEPLOYMENT_MODE": mode})
    return {
        name: templar.template(trust_as_template(str(definition.get(name, ""))))
        for name in BOOLEANS.values()
    }


def _offenders() -> list[str]:
    found: list[str] = []
    for raw in sorted(iter_non_ignored_files()):
        path = Path(raw)
        if path.suffix not in SUFFIXES:
            continue
        relative = path.relative_to(PROJECT_ROOT)
        if relative == DEFINITION:
            continue
        try:
            lines = read_text(str(path)).splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        for number, line in enumerate(lines, 1):
            match = COMPARISON.search(line)
            if match:
                found.append(f"{relative}:{number}: {match.group(0)}")
    return found


class TestDeploymentModeBooleans(unittest.TestCase):
    def test_no_file_compares_the_mode_to_a_string(self) -> None:
        offenders = _offenders()

        self.assertEqual(
            offenders,
            [],
            f"{len(offenders)} comparison(s) spell out the deployment mode. Use "
            f"the named boolean instead:\n"
            + "\n".join(f"    == '{k}'  ->  {v}" for k, v in BOOLEANS.items())
            + "\n\n"
            + "\n".join(offenders[:20]),
        )

    def test_the_definition_still_declares_every_mode(self) -> None:
        for mode in STACK_MODES:
            with self.subTest(mode):
                self.assertEqual(
                    {name: key == mode for key, name in BOOLEANS.items()},
                    mode_booleans(mode),
                    f"{DEFINITION} no longer answers the {mode} mode with real booleans",
                )


if __name__ == "__main__":
    unittest.main()
