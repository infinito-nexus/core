# covers: roles/web-app-pihole/files/shell/start_pod.sh roles/web-app-pihole/meta/services.yml roles/web-app-pihole/meta/volumes.yml roles/web-app-pihole/templates/env.j2 roles/web-app-pihole/vars/main.yml tests/utils/pod_image.py group_vars/all/08_networks.yml tests/integration/infrastructure/kubernetes/_start.py tests/integration/infrastructure/kubernetes/_translate.py roles/web-app-pihole/tests/integration/python/fixtures/**
from __future__ import annotations

import time
import tomllib
import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.integration.infrastructure.kubernetes._translate import NETWORKS
from tests.utils.unprivileged import unprivileged
from utils import PROJECT_ROOT
from utils.cache.files import read_text

FIXTURES = Path(__file__).parent / "fixtures"
SCRIPT = PROJECT_ROOT / "roles/web-app-pihole/files/shell/start_pod.sh"
DATABASE = "/etc/pihole/gravity.db"
SETTINGS = "etc/pihole/pihole.toml"
DAY = 86400


def _loaded(days: int) -> str:
    return str(int(time.time()) - days * DAY)


class TestStartRights(StartCase, unittest.TestCase):
    role = "web-app-pihole"
    service = "pihole"
    command = (str(FIXTURES / "start.sh"), str(SCRIPT))
    env = "templates/env.j2"
    tools = FIXTURES / "image"
    files: ClassVar[dict[str, str]] = {
        "/usr/bin/bash_functions.sh": "migrate_gravity() { :; }\n",
        "/opt/pihole/pihole-FTL-poststop.sh": "",
        DATABASE: _loaded(8),
    }

    @unprivileged
    def test_lists_of_last_week_are_loaded_into_the_running_server(self) -> None:
        image, done = self.start()
        self.assertEqual(
            (done.returncode, done.stdout), (0, "lists loaded\n"), done.stderr
        )
        settings = tomllib.loads(read_text(str(image.root / SETTINGS)))
        self.assertEqual(
            settings["dns"]["upstreams"], NETWORKS["NETWORK_PUBLIC_DNS_RESOLVERS"]
        )

    @unprivileged
    def test_a_start_with_new_lists_and_settings_leaves_both_alone(self) -> None:
        kept = "[dns]\nupstreams = []\n"
        self.files = {**self.files, DATABASE: _loaded(1), f"/{SETTINGS}": kept}
        image, done = self.start()
        self.assertEqual((done.returncode, done.stdout), (0, ""), done.stderr)
        self.assertEqual(kept, read_text(str(image.root / SETTINGS)))


if __name__ == "__main__":
    unittest.main()
