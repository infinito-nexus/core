from __future__ import annotations

import unittest
from pathlib import Path

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.files import PROJECT_ROOT, read_text

ROLE = PROJECT_ROOT / "roles" / "web-app-openclaw"
SCRIPT = ROLE / "tests" / "e2e" / "cli" / "test.sh"
TEST_ENV = ROLE / "templates" / "test.env.j2"
PUBLISHED_KEY = "GATEWAY_PUBLISHED"
FIXTURES = Path(__file__).parent / "fixtures"


def published(compose_mode: str) -> str:
    """Args:
        compose_mode: the effective deploy mode of the role.

    Returns:
        The value ``templates/test.env.j2`` renders for ``GATEWAY_PUBLISHED``.
    """
    prefix = f"{PUBLISHED_KEY}="
    line = next(
        line
        for line in read_text(str(TEST_ENV)).splitlines()
        if line.startswith(prefix)
    )
    templar = Templar(loader=DataLoader(), variables={"compose_mode": compose_mode})
    return str(templar.template(trust_as_template(line[len(prefix) :])))


class TestGatewayPortProbe(unittest.TestCase):
    def test_the_template_publishes_the_port_only_in_compose(self) -> None:
        self.assertEqual("true", published("compose"))
        self.assertEqual("false", published("swarm"))


if __name__ == "__main__":
    unittest.main()
