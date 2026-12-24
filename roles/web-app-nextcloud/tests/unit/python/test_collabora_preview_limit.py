# covers: roles/web-app-nextcloud/meta/addons/richdocuments.yml
from __future__ import annotations

import unittest
from urllib.parse import urlsplit

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.networks.reachability import CLEARNET, TOR, network_of

ADDON = PROJECT_ROOT / "roles/web-app-nextcloud/meta/addons/richdocuments.yml"
KEY = "preview_conversion_timeout"
CLEARNET_URL = "https://office.infinito.example"
ONION_URL = "http://office." + "a" * 56 + ".onion"


def _limit(*, collabora_url: str, multipliers: dict[str, int]) -> int:
    """
    Args:
        collabora_url: the address Collabora is served on.
        multipliers: what the ``timeout`` lookup multiplies a base by, per network.

    Returns:
        What the richdocuments entry of ``preview_conversion_timeout`` renders to.
    """

    def lookup(name: str, base: int, *, network: str) -> int:
        return base * {"timeout": multipliers}[name][network]

    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["network_of"] = network_of
    env.filters["urlsplit"] = lambda url, part: getattr(urlsplit(url), part)
    env.globals["lookup"] = lookup
    (value,) = (
        entry["configvalue"]
        for entry in load_yaml_any(str(ADDON))["config"]["plugin_configuration"]
        if entry["configkey"] == KEY
    )
    return int(env.from_string(value).render(NEXTCLOUD_COLLABORA_URL=collabora_url))


class TestCollaboraPreviewLimit(unittest.TestCase):
    def test_the_network_of_collabora_decides_how_far_the_limit_stretches(self):
        plain = _limit(collabora_url=CLEARNET_URL, multipliers={CLEARNET: 1})
        self.assertGreater(plain, 0)
        for multiplier in (3, 7):
            with self.subTest(multiplier=multiplier):
                self.assertEqual(
                    _limit(collabora_url=ONION_URL, multipliers={TOR: multiplier}),
                    multiplier * plain,
                )


if __name__ == "__main__":
    unittest.main()
