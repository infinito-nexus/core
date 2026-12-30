# covers: roles/sys-ctl-mtn-cert-renew/** plugins/lookup/container_address.py
from __future__ import annotations

import configparser
import shlex
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any

ROLE = PROJECT_ROOT / "roles/sys-ctl-mtn-cert-renew"
PROXY = ("container_address", "svc-prx-openresty", "openresty")
ADDRESSES = {
    "compose": "openresty",
    "swarm": '"$(/usr/bin/resolve-container-id openresty openresty)"',
}


def variables_of_the_unit() -> dict[str, object]:
    """
    Returns:
        The variables the role hands to ``sys-service``, which renders the unit.
    """
    return next(
        task["vars"]
        for task in load_yaml_any(str(ROLE / "tasks/00_core.yml"))
        if task.get("include_role") == {"name": "sys-service"}
    )


def after_a_renewal(cluster: str, caller: str) -> list[str]:
    """
    Args:
        cluster: the ``DEPLOYMENT_MODE`` of the node.
        caller: the ``compose_mode_force`` of the role that includes this one.

    Returns:
        The words of ``ExecStartPost``.
    """
    scope = {"compose_mode_force": caller, **variables_of_the_unit()}
    address = ADDRESSES[scope["compose_mode_force"] or cluster]
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    unit = configparser.ConfigParser(interpolation=None)
    unit.read_string(
        env.from_string(read_text(str(ROLE / "templates/systemctl.service.j2"))).render(
            lookup=lambda *terms: {PROXY: address}[terms],
            SYS_SERVICE_ON_FAILURE_COMPOSE="alarm.service",
        )
    )
    return shlex.split(unit["Service"]["ExecStartPost"])


class TestRenewalUnit(unittest.TestCase):
    def test_the_proxy_takes_the_new_certificates_without_a_restart(self):
        for cluster, address in ADDRESSES.items():
            for caller in ("", "compose"):
                with self.subTest(cluster=cluster, caller=caller):
                    self.assertEqual(
                        after_a_renewal(cluster, caller),
                        [
                            "/bin/sh",
                            "-c",
                            f"container exec {address} openresty -s reload",
                        ],
                        "a restart cuts every connection and empties the memory of "
                        "the session watch, which signs every onion visitor out",
                    )


if __name__ == "__main__":
    unittest.main()
