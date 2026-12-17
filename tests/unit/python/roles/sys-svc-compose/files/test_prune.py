import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils import PROJECT_ROOT
from utils.roles.mapping import (
    ROLE_FILE_DEFAULTS_MAIN,
    ROLE_FILE_HANDLERS_MAIN,
    ROLE_FILE_META_SERVICES,
)

ROLE = PROJECT_ROOT / "roles/sys-svc-compose"

DEFAULTS = DataLoader().load_from_file(
    str(ROLE / ROLE_FILE_DEFAULTS_MAIN), trusted_as_template=True
)
PRUNE = DataLoader().load_from_file(str(ROLE / ROLE_FILE_META_SERVICES))["svc-compose"][
    "prune"
]
ROLE_VARIABLES = {
    **DEFAULTS,
    "COMPOSE_PRUNE_FREE_FLOOR_MIB": PRUNE["free_floor_mib"],
    "COMPOSE_PRUNE_REPEAT_BELOW_PERCENT": PRUNE["repeat_below_percent"],
}
HANDLERS = DataLoader().load_from_file(
    str(ROLE / ROLE_FILE_HANDLERS_MAIN), trusted_as_template=True
)
PRUNE_HANDLER = next(h for h in HANDLERS if "ansible.builtin.script" in h)
RECORD_HANDLER = next(h for h in HANDLERS if "ansible.builtin.set_fact" in h)


def handler_env(last_free_mib):
    """
    Args:
        last_free_mib: compose_prune_last_free_mib when the prune handler runs.

    Returns:
        The environment the prune handler passes prune.sh under the role
        defaults and the prune values of meta/services.yml.
    """
    variables = {**ROLE_VARIABLES, "compose_prune_last_free_mib": last_free_mib}
    rendered = Templar(loader=DataLoader(), variables=variables).template(
        PRUNE_HANDLER["environment"]
    )
    return {key: str(value) for key, value in rendered.items()}


class TestPruneScript(unittest.TestCase):
    def test_record_handler_follows_the_prune_on_its_topics(self):
        self.assertLess(HANDLERS.index(PRUNE_HANDLER), HANDLERS.index(RECORD_HANDLER))
        self.assertEqual(RECORD_HANDLER["listen"], PRUNE_HANDLER["listen"])


if __name__ == "__main__":
    unittest.main()
