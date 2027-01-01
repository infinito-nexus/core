# covers: cli/meta/ci/** cli/administration/deploy/development/inventory/** cli/administration/inventory/validate/topology.py utils/tests/swarm/derive_includes.py roles/*/meta/tests.yml roles/*/meta/services.yml
"""Every Kubernetes job CI plans gets an inventory that a deploy accepts."""

from __future__ import annotations

import os
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from cli.administration.deploy.development.inventory import plan_dev_inventory_matrix
from cli.administration.inventory.validate.topology import (
    validate_kubernetes_roles,
    validate_kubernetes_topology,
)
from cli.meta.ci import matrix
from utils import PROJECT_ROOT
from utils.cache.yaml import dump_yaml
from utils.github.variant import network, pools, vpn
from utils.modes import KUBERNETES
from utils.networks.proxy import REVERSE_PROXY_APPLICATION_ID
from utils.roles.lifecycle import tested_lifecycles
from utils.tests.swarm.derive_includes import derive_includes

ROLES = PROJECT_ROOT / "roles"


def _jobs() -> list[dict[str, str]]:
    """
    Returns:
        Every Kubernetes job of a run over all roles, as the matrix plans it.
    """
    return matrix.entries_of(
        modes=(KUBERNETES,),
        whitelist="",
        priority="",
        lifecycles=" ".join(sorted(tested_lifecycles())),
        sweep=0,
        network_input=network.resolve_network_input(None),
        vpn_mode=vpn.resolve_vpn_mode(None),
        distros=pools.resolve_distros(""),
        filesystems=pools.resolve_filesystems(""),
    )


def _groups(job: dict[str, str]) -> list[str]:
    """
    Args:
        job: one row of the matrix.

    Returns:
        The roles its lab deploys.
    """
    app = job["apps"]
    settings = {"INFINITO_DEPLOY_MODE": KUBERNETES, "disable": job["disable"]}
    with (
        mock.patch.dict(os.environ, settings),
        tempfile.TemporaryDirectory() as folder,
    ):
        rounds = plan_dev_inventory_matrix(
            roles_dir=str(ROLES), primary_apps=[app], base_inventory_dir=folder
        )
        return list(derive_includes(app, variants=rounds[int(job["variant"])][2]))


def _refusals(job: dict[str, str]) -> list[str]:
    """
    Args:
        job: one row of the matrix.

    Returns:
        What the check before the playbook says about the inventory of its lab.
    """
    hosts = {group: {"hosts": {"node": {}}} for group in _groups(job)}
    with tempfile.TemporaryDirectory() as folder:
        dump_yaml(Path(folder) / "devices.yml", {"all": {"children": hosts}})
        return [
            *validate_kubernetes_topology(folder),
            *validate_kubernetes_roles(folder, ROLES),
        ]


class TestKubernetesRows(unittest.TestCase):
    def test_no_planned_job_is_refused_before_it_starts(self) -> None:
        jobs = _jobs()
        self.assertIn("svc-ai-tika", {job["apps"] for job in jobs})
        for job in jobs:
            with self.subTest(app=job["apps"], variant=job["variant"]):
                self.assertEqual([], _refusals(job))

    def test_no_planned_job_switches_the_proxy_of_the_cluster_off(self) -> None:
        for job in _jobs():
            with self.subTest(app=job["apps"], variant=job["variant"]):
                self.assertNotIn(REVERSE_PROXY_APPLICATION_ID, job["disable"].split())

    def test_no_planned_job_deploys_the_design_without_the_cdn_that_serves_it(
        self,
    ) -> None:
        for job in _jobs():
            with self.subTest(app=job["apps"], variant=job["variant"]):
                served = {"web-svc-design", "web-svc-cdn"} & {*_groups(job)}
                self.assertNotEqual({"web-svc-design"}, served)


if __name__ == "__main__":
    unittest.main()
