# covers: roles/svc-virt-kata/** roles/svc-k3s-member/meta/services.yml
from __future__ import annotations

import re
import unittest
from copy import deepcopy
from typing import Any

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

ROLES = PROJECT_ROOT / "roles"
ROLE = ROLES / "svc-virt-kata"
META = str(ROLE / ROLE_FILE_META_SERVICES)
SUM = "0123456789abcdef" * 8
PROGRAM = "runsc"
PROCESSOR = "x86_64"


def _pinned(**sums: str) -> dict[str, Any]:
    """
    Args:
        sums: what the role holds for the program, by processor.

    Returns:
        The gVisor release of the role with these sums and no other.
    """
    gvisor = deepcopy(load_yaml_any(META)["kata"]["gvisor"])
    return {**gvisor, "sha512": {PROGRAM: sums}}


def _known(gvisor: dict[str, Any]) -> Templar:
    """
    Args:
        gvisor: the release the role pins.
    """
    names = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
    return Templar(
        loader=DataLoader(),
        variables={
            **{name: trust_as_template(value) for name, value in names.items()},
            "SVC_VIRT_KATA_GVISOR": gvisor,
            "ansible_facts": {"architecture": PROCESSOR},
            "inventory_hostname": "s1",
            "virt_kata_program": PROGRAM,
        },
    )


class TestInstall(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.refusal, cls.download = load_yaml_any(str(ROLE / "tasks/utils/install.yml"))

    def test_a_program_without_a_sum_stops_the_deploy_and_names_where_it_goes(
        self,
    ) -> None:
        asserted = self.refusal["ansible.builtin.assert"]
        condition = trust_as_template(asserted["that"])
        for sums, held in (
            ({PROCESSOR: SUM}, True),
            ({PROCESSOR: ""}, False),
            ({"aarch64": SUM}, False),
        ):
            with self.subTest(sums=sums):
                known = _known(_pinned(**sums))
                self.assertIs(held, known.evaluate_conditional(condition))
        told = _known(_pinned()).template(trust_as_template(asserted["fail_msg"]))
        for part in (f"{ROLE.name}/{ROLE_FILE_META_SERVICES}", PROGRAM, PROCESSOR):
            self.assertIn(part, told)

    def test_the_download_is_compared_with_the_sum_of_the_role(self) -> None:
        given = self.download["vars"]
        known = _known(_pinned(**{PROCESSOR: SUM}))
        compared = known.template(trust_as_template(given["fetch_sum"]))
        self.assertEqual(f"sha512:{SUM}", compared)
        for loaded in known.template(trust_as_template(given["fetch_sources"])):
            self.assertTrue(loaded.endswith(f"/{PROCESSOR}/{PROGRAM}"), loaded)
            self.assertNotIn("{", loaded)

    def test_every_program_of_a_cluster_has_a_place_for_its_sums(self) -> None:
        sums = load_yaml_any(META)["kata"]["gvisor"]["sha512"]
        member = load_yaml_any(str(ROLES / "svc-k3s-member" / ROLE_FILE_META_SERVICES))
        for program in member["member"]["sandbox"]["programs"]:
            for processor, value in sums[program].items():
                with self.subTest(program=program, processor=processor):
                    self.assertIn(f"sha256_{processor}", member["member"])
                    self.assertRegex(value, re.compile(r"^[0-9a-f]{128}$"))


if __name__ == "__main__":
    unittest.main()
