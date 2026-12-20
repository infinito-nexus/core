from __future__ import annotations

import json
import re
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils.cache.files import PROJECT_ROOT, read_text

_TEMPLATE = PROJECT_ROOT / "roles/web-svc-git-webhook/templates/env.j2"
_LINE = re.compile(r"^WEBHOOK_PROVIDERS=.*$", re.MULTILINE)


def _render(mode: str, providers: dict) -> str:
    line = _LINE.search(read_text(str(_TEMPLATE)))
    assert line, f"{_TEMPLATE} no longer renders WEBHOOK_PROVIDERS"
    templar = Templar(
        loader=DataLoader(),
        variables={"DEPLOYMENT_MODE": mode, "GIT_WEBHOOK_PROVIDERS": providers},
    )
    rendered = templar.template(trust_as_template(line.group(0)))
    return rendered.split("=", 1)[1]


class TestWebhookProvidersEnv(unittest.TestCase):
    def test_swarm_value_decodes_to_the_provider_map_in_one_load(self):
        providers = {
            f"/{name}": {
                "provider": name,
                "secret": secret,
                "api_url": f"https://{name}.invalid/api",
                "token": "",
            }
            for name, secret in (("github", "s3cr3t"), ("gitea", ""))
        }
        self.assertEqual(json.loads(_render("swarm", providers)), providers)


if __name__ == "__main__":
    unittest.main()
