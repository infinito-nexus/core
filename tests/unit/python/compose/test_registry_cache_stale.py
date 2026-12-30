# covers: ansible.cfg meta/distros.yml plugins/__init__.py plugins/filter/__init__.py plugins/filter/docker/__init__.py plugins/filter/docker/service_enabled.py plugins/filter/get/__init__.py plugins/filter/get/entity_name.py plugins/filter/merge/__init__.py plugins/filter/merge/with_defaults.py plugins/lookup/__init__.py plugins/lookup/compose_volumes.py plugins/lookup/container_healthcheck.py roles/svc-registry-cache/files/nginx.manifest.stale.conf roles/svc-registry-cache/meta/volumes.yml roles/svc-registry-cache/vars/main.yml tests/unit/python/roles/__init__.py roles/svc-registry-cache/tests/unit/python/__init__.py roles/svc-registry-cache/tests/unit/python/_render.py roles/svc-registry-cache/tests/unit/python/test_vendor_caches.py utils/annotations/__init__.py utils/annotations/message.py utils/cache/addons.py utils/cache/applications.py utils/cache/base.py utils/cache/carrier.py utils/cache/domains.py utils/cache/errors.py utils/cache/reset.py utils/cache/role/__init__.py utils/cache/role/config.py utils/cache/schema_credentials.py utils/cache/tokens.py utils/cache/users/__init__.py utils/cache/users/accounts.py utils/cache/users/email_policy.py utils/cache/users/forwards.py utils/cache/users/placeholders.py utils/cache/users/reservations.py utils/cache/users/scope.py utils/cache/variants.py utils/cache/yaml.py utils/distros.py utils/docker/__init__.py utils/docker/healthcheck/__init__.py utils/docker/healthcheck/compose.py utils/docker/healthcheck/prefixes.py utils/docker/healthcheck/probes.py utils/domains/__init__.py utils/domains/application_domain_index.py utils/github/__init__.py utils/github/variant/__init__.py utils/github/variant/pools.py utils/mail/__init__.py utils/mail/policy.py utils/mail/provider.py utils/manager/__init__.py utils/manager/value_generator.py utils/networks/__init__.py utils/networks/instances.py utils/networks/reachability.py utils/openbao_client.py utils/paths.py utils/roles/applications/__init__.py utils/roles/applications/config.py utils/roles/applications/mcp.py utils/roles/applications/mounts.py utils/roles/applications/services/__init__.py utils/roles/applications/services/database.py utils/roles/applications/services/registry.py utils/roles/applications/services/sso.py utils/roles/categories.py utils/roles/entity/__init__.py utils/roles/entity/name.py utils/roles/mapping.py utils/roles/meta_lookup.py utils/roles/validation/__init__.py utils/roles/validation/invokable.py utils/security/__init__.py utils/security/engine.py utils/storage/__init__.py utils/storage/nfs.py utils/templating/__init__.py utils/templating/ansible.py utils/templating/expr.py utils/tls/__init__.py utils/tls/client.py utils/tls/common.py utils/yaml_bootstrap.py
"""The registry cache answers from its cached copy while an upstream registry returns 503."""

from __future__ import annotations

import importlib
import shlex
import unittest

from utils.cache.files import PROJECT_ROOT, read_text

role = importlib.import_module("roles.svc-registry-cache.tests.unit.python._render")

TARGET = "/etc/nginx/nginx.manifest.stale.conf"
OVERRIDE = (
    PROJECT_ROOT
    / "roles"
    / "svc-registry-cache"
    / "files"
    / "nginx.manifest.stale.conf"
)
UPSTREAM = (
    "    # Just like the common block, but adds proxy_cache_use_stale\n"
    '    include "/etc/nginx/nginx.manifest.common.conf";\n'
    "    proxy_cache_use_stale  error timeout http_500 http_502 http_504 http_429;\n"
)


def _parse_directives(conf: str) -> list[list[str]]:
    """
    Args:
        conf: text of an nginx config fragment.

    Returns:
        Every directive, as its name followed by its arguments, quotes and
        comments dropped.
    """
    lexer = shlex.shlex(conf, posix=True, punctuation_chars=";")
    lexer.whitespace_split = True
    directives: list[list[str]] = []
    current: list[str] = []
    for token in lexer:
        if token == ";":
            directives.append(current)
            current = []
        else:
            current.append(token)
    return directives


def _stale_conditions(conf: str) -> set[str]:
    """
    Args:
        conf: text of an nginx config fragment.

    Returns:
        The conditions every ``proxy_cache_use_stale`` directive names.
    """
    return {
        condition
        for directive in _parse_directives(conf)
        if directive[:1] == ["proxy_cache_use_stale"]
        for condition in directive[1:]
    }


def _bridges_503(conf: str) -> bool:
    """Whether *conf* serves a cached copy while the upstream answers 503.

    Args:
        conf: text of an nginx config fragment.
    """
    return "http_503" in _stale_conditions(conf)


def _registry_cache() -> dict:
    """Returns:
    The role volumes the multi-proxy flavor mounts into its cache service.
    """
    volumes = role.load_yaml(str(role.VOLUMES))
    return {
        "volumes": [
            {**volume, "target": mount["target"]}
            for volume in volumes.values()
            for mount in volume["mounts"]
            if mount["service"] == "cache" and "'multi-proxy'" in mount.get("when", "")
        ]
    }


def _bind_at(service: dict, target: str) -> dict | None:
    """Args:
        service: the mounts of one compose service.
        target: container path of the mount.

    Returns:
        The bind *service* mounts at *target*, if any.
    """
    for entry in service.get("volumes", []):
        if isinstance(entry, dict) and entry.get("target") == target:
            return entry
    return None


def _shipped(source: str) -> dict | None:
    """Args:
        source: the bind source of a mount.

    Returns:
        The role file the multi-proxy tasks ship to *source*, if any.
    """
    volume = next(
        key
        for key, entry in role.load_yaml(str(role.VOLUMES)).items()
        if entry.get("source") == source
    )
    for entry in role.multi_proxy_files():
        if f"'{volume}').source" in entry["dest"]:
            return entry
    return None


class TestStaleConfig(unittest.TestCase):
    def test_upstream_file_does_not_bridge_a_503(self) -> None:
        self.assertFalse(_bridges_503(UPSTREAM))

    def test_override_keeps_every_upstream_condition(self) -> None:
        upstream = _stale_conditions(UPSTREAM)
        override = _stale_conditions(read_text(str(OVERRIDE)))
        self.assertTrue(upstream)
        self.assertEqual(upstream - override, set())
        self.assertEqual(override - upstream, {"http_503"})


class TestRegistryCacheMount(unittest.TestCase):
    def test_the_override_is_bound_read_only_over_the_image_file(self) -> None:
        bind = _bind_at(_registry_cache(), TARGET)
        self.assertIsNotNone(bind)
        self.assertEqual(bind["type"], "bind")
        self.assertTrue(bind["read_only"])
        shipped = _shipped(bind["source"])
        self.assertIsNotNone(shipped)
        self.assertEqual((role.ROLE / "files" / shipped["src"]).resolve(), OVERRIDE)
        self.assertTrue(OVERRIDE.is_file())

    def test_a_service_without_the_bind_is_detected(self) -> None:
        service = dict(_registry_cache())
        service["volumes"] = [
            v for v in service["volumes"] if _bind_at({"volumes": [v]}, TARGET) is None
        ]
        self.assertIsNone(_bind_at(service, TARGET))


if __name__ == "__main__":
    unittest.main()
