# covers: group_vars/all/00_general.yml inventories/development/tools.yml.j2 meta/languages.yml
"""The alias the readiness probe expects is the one the lane deploys."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.env.handlers.infinito.cache.paths import BASE_KEY
from utils.env.handlers.infinito.tools.models import KEY as MODELS_KEY
from utils.inventory.tools import LANE_MODEL_ALIAS
from utils.inventory.tools_vars import TEMPLATE, render

OLLAMA_ROLE = "svc-ai-ollama"
LANE_ENV = {BASE_KEY: "/srv/cache", MODELS_KEY: "/srv/cache/models"}


class TestLaneModel(unittest.TestCase):
    def test_the_rendered_inventory_pins_the_alias_the_probe_expects(self) -> None:
        """Two places name the model, and nothing else keeps them equal.

        The inventory carries the entry because that is where inventory data
        belongs, and the probe needs the bare alias before any render has
        run, because ``ensure`` asks whether the lane serves before the
        deploy that writes the rendered file. A lane serving one model while
        the probe expects another never reports ready and redeploys on every
        call.

        The render runs in a scratch root: inside the test container a render
        into the real tree leaves a nobody-owned tools.rendered.yml behind,
        and the host-side test-oracle then dies writing it (EACCES).
        """
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / TEMPLATE).parent.mkdir(parents=True)
            shutil.copy(Path(PROJECT_ROOT) / TEMPLATE, root / TEMPLATE)
            rendered = load_yaml_any(str(render(root, ["en"], LANE_ENV)))
        ollama = rendered["applications"][OLLAMA_ROLE]["services"]["ollama"]

        self.assertEqual(
            [LANE_MODEL_ALIAS],
            [model["alias"] for model in ollama["preload_models"]],
        )


if __name__ == "__main__":
    unittest.main()
