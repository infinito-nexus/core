# covers: ansible.cfg meta/distros.yml plugins/__init__.py plugins/filter/__init__.py plugins/filter/docker/__init__.py plugins/filter/docker/service_enabled.py plugins/filter/get/__init__.py plugins/filter/get/entity_name.py plugins/filter/merge/__init__.py plugins/filter/merge/with_defaults.py plugins/lookup/__init__.py plugins/lookup/compose_volumes.py plugins/lookup/container_healthcheck.py roles/svc-registry-cache/files/shell/entrypoint.sh roles/svc-registry-cache/meta/services.yml roles/svc-registry-cache/meta/volumes.yml roles/svc-registry-cache/templates/compose.yml.j2 roles/svc-registry-cache/vars/main.yml tests/unit/python/roles/__init__.py roles/svc-registry-cache/tests/unit/python/__init__.py roles/svc-registry-cache/tests/unit/python/_render.py roles/svc-registry-cache/tests/unit/python/test_vendor_caches.py utils/annotations/__init__.py utils/annotations/message.py utils/cache/addons.py utils/cache/applications.py utils/cache/base.py utils/cache/carrier.py utils/cache/domains.py utils/cache/errors.py utils/cache/files.py utils/cache/gitignore.py utils/cache/reset.py utils/cache/role/__init__.py utils/cache/role/config.py utils/cache/schema_credentials.py utils/cache/tokens.py utils/cache/users/__init__.py utils/cache/users/accounts.py utils/cache/users/email_policy.py utils/cache/users/forwards.py utils/cache/users/placeholders.py utils/cache/users/reservations.py utils/cache/users/scope.py utils/cache/variants.py utils/distros.py utils/docker/__init__.py utils/docker/healthcheck/__init__.py utils/docker/healthcheck/compose.py utils/docker/healthcheck/prefixes.py utils/docker/healthcheck/probes.py utils/domains/__init__.py utils/domains/application_domain_index.py utils/github/__init__.py utils/github/variant/__init__.py utils/github/variant/pools.py utils/mail/__init__.py utils/mail/policy.py utils/mail/provider.py utils/manager/__init__.py utils/manager/value_generator.py utils/networks/__init__.py utils/networks/instances.py utils/networks/reachability.py utils/openbao_client.py utils/paths.py utils/roles/__init__.py utils/roles/applications/__init__.py utils/roles/applications/config.py utils/roles/applications/mcp.py utils/roles/applications/mounts.py utils/roles/applications/services/__init__.py utils/roles/applications/services/database.py utils/roles/applications/services/registry.py utils/roles/applications/services/sso.py utils/roles/categories.py utils/roles/custom.py utils/roles/entity/__init__.py utils/roles/entity/name.py utils/roles/mapping.py utils/roles/meta_lookup.py utils/roles/validation/__init__.py utils/roles/validation/invokable.py utils/security/__init__.py utils/security/engine.py utils/storage/__init__.py utils/storage/nfs.py utils/templating/__init__.py utils/templating/ansible.py utils/templating/expr.py utils/tls/__init__.py utils/tls/client.py utils/tls/common.py utils/yaml_bootstrap.py
from __future__ import annotations

import importlib
import os
import unittest

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_str

role = importlib.import_module("roles.svc-registry-cache.tests.unit.python._render")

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
