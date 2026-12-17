from __future__ import annotations

import importlib
import os
import unittest

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_str

role = importlib.import_module("tests.unit.python.roles.svc-registry-cache._render")

IMAGE_ENTRYPOINT = "/entrypoint.sh"
WRAPPER = (
    PROJECT_ROOT / "roles" / "svc-registry-cache" / "files" / "shell" / "entrypoint.sh"
)
IMAGE_CONF = "/etc/nginx/conf.d/cache_max_size.conf"
IMAGE_IDLE = "inactive=$CACHE_INACTIVE"
UPSTREAM = (
    "#! /bin/bash\n"
    "set -Eeuo pipefail\n"
    "CACHE_MAX_SIZE=${CACHE_MAX_SIZE:-32g}\n"
    "CACHE_INACTIVE=${CACHE_INACTIVE:-60d}\n"
    'echo "proxy_cache_path /docker_mirror_cache levels=1:2 max_size=$CACHE_MAX_SIZE '
    f"{IMAGE_IDLE} "
    'keys_zone=cache:10m use_temp_path=off;" > /etc/nginx/conf.d/cache_max_size.conf\n'
)
DOTENV = {
    "INFINITO_CACHE_REGISTRY_MAX_SIZE": "40g",
    "INFINITO_CACHE_MAX_IDLE_DAYS": "30",
    "INFINITO_CACHE_REGISTRIES": "ghcr.io",
}


def _multi_proxy(dotenv: dict[str, str]) -> dict[str, object]:
    """Args:
        dotenv: the values `.env` holds, as the infra inventory hands them to the role.

    Returns:
        The ``services.cache.multi_proxy`` keys the infra inventory sets.
    """
    return {
        "registries": dotenv["INFINITO_CACHE_REGISTRIES"].split(),
        "max_size": dotenv["INFINITO_CACHE_REGISTRY_MAX_SIZE"],
        "max_idle_days": dotenv["INFINITO_CACHE_MAX_IDLE_DAYS"],
    }


def _environment(dotenv: dict[str, str]) -> dict[str, str]:
    """Args:
        dotenv: the values `.env` holds.

    Returns:
        The env file the role renders for the multi-proxy flavor.
    """
    return role.env_values(
        role.render("env.j2", "multi-proxy", multi_proxy=_multi_proxy(dotenv))
    )


def _service(dotenv: dict[str, str]) -> dict:
    return load_yaml_str(
        role.render("compose.yml.j2", "multi-proxy", multi_proxy=_multi_proxy(dotenv))
    )["services"]["cache"]


class TestRegistryCacheBounds(unittest.TestCase):
    def test_the_service_runs_the_image_entrypoint_through_the_wrapper(self) -> None:
        service = _service(DOTENV)
        target = service["entrypoint"][0]
        self.assertEqual(service["entrypoint"][1:], [IMAGE_ENTRYPOINT])
        volume, mount = role.volume_mount("multi_proxy_entrypoint")
        self.assertEqual(mount["target"], target)
        self.assertEqual(volume["type"], "bind")
        self.assertTrue(volume["read_only"])
        src = WRAPPER.relative_to(role.ROLE / "files").as_posix()
        shipped = [f for f in role.multi_proxy_files() if f["src"] == src]
        self.assertEqual(len(shipped), 1)
        self.assertEqual(shipped[0]["mode"], "0755")
        self.assertIn("'multi_proxy_entrypoint').source", shipped[0]["dest"])
        self.assertEqual((role.ROLE / "files" / shipped[0]["src"]).resolve(), WRAPPER)
        self.assertTrue(os.access(WRAPPER, os.X_OK))


if __name__ == "__main__":
    unittest.main()
