from __future__ import annotations

import json
import unittest
from pathlib import Path

from tests.utils.wazuh.relay import NOW, ROLE, event, journal, load_relay, settings
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.wazuh.content import FOLDER
from utils.roles.applications.wazuh.monitoring import read_role

relay = load_relay()


def profile(application: str) -> dict[str, str]:
    contract = read_role(PROJECT_ROOT / "roles" / application).contract
    chosen = contract.profile if contract else "full"
    return {application.replace("-", "_"): chosen}


class TestTheSamplesOfTheRoles(unittest.TestCase):
    def test_a_sample_looks_like_a_line_of_the_service(self) -> None:
        for listed in sorted(PROJECT_ROOT.glob(f"roles/*/{FOLDER}/samples.yml")):
            for sample in load_yaml_any(str(listed)):
                with self.subTest(sample=sample["name"]):
                    line = sample["line"]
                    origin, text = line["infinito"], line["message"]
                    if origin["source"] == ROLE.name:
                        text = json.dumps({**origin, "text": text})
                    given = settings(Path("/tmp"), **profile(origin["application"]))
                    chosen = relay.Filter(given)
                    read = chosen.read(journal(origin["source"], text), NOW)
                    sent = event(chosen.payload(read))
                    self.assertEqual({**line, "time": sent["time"]}, sent)


if __name__ == "__main__":
    unittest.main()
