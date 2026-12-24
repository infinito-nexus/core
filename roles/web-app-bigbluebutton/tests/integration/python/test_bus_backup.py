# covers: roles/web-app-bigbluebutton/** roles/web-app-bigbluebutton/tests/integration/*/** utils/** group_vars/** plugins/** library/** templates/** roles/svc-bkp-volume-2-local/**
from __future__ import annotations

import importlib.util
import unittest
import unittest.mock as mock
from typing import Any

from ansible.plugins.loader import lookup_loader
from baudolo.backup import policy
from jinja2 import ChainableUndefined, Environment, select_autoescape

from plugins.lookup import container_image, image, registry_vendors
from tests.integration.roles import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_VOLUMES,
    ROLE_FILE_VARS_MAIN,
)

ROLE = "web-app-bigbluebutton"
ROLE_DIR = PROJECT_ROOT / "roles" / ROLE
OVERLAY = ROLE_DIR / "templates/compose.override.yml.j2"
BACKUP_LOOKUPS = PROJECT_ROOT / "roles/svc-bkp-volume-2-local/lookup_plugins"
APPLICATION = {
    "services": load_yaml_any(ROLE_DIR / ROLE_FILE_META_SERVICES),
    "volumes": load_yaml_any(ROLE_DIR / ROLE_FILE_META_VOLUMES),
}
PLAYS: tuple[dict[str, Any], ...] = (
    {"DEPLOYMENT_MODE": "compose"},
    {
        "DEPLOYMENT_MODE": "swarm",
        "swarm": {"registry": {"host": "manager", "port": 5000}},
    },
)


def nested_lookup(name: str, *_args: Any, **_kwargs: Any) -> Any:
    """
    Args:
        name: the lookup another lookup asks the plugin loader for.

    Returns:
        The real plugin; ``applications`` answers with the declarations of the role.
    """
    if name == "applications":
        return mock.Mock(run=lambda *_a, **_k: [{ROLE: APPLICATION}])
    return {"image": image, "registry_vendors": registry_vendors}[name].LookupModule()


def baudolo_list(name: str, terms: list[Any], play: dict[str, Any]) -> list[str]:
    """
    Args:
        name: a lookup of the backup role.
        terms: the terms the backup role passes it.
        play: the play variables.

    Returns:
        The list the backup role hands to baudolo.
    """
    spec = importlib.util.spec_from_file_location(name, BACKUP_LOOKUPS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.LookupModule().run(terms, variables=play)[0]


def deployed_image(service: str, play: dict[str, Any]) -> str:
    """
    Args:
        service: a compose service of the upstream project.
        play: the play variables.

    Returns:
        The image the rendered overlay gives the service.
    """
    role_vars = load_yaml_any(ROLE_DIR / ROLE_FILE_VARS_MAIN)
    variables = {**play, "compose_mode_force": role_vars["compose_mode_force"]}

    def lookup(name: str, *terms: Any, **_kwargs: Any) -> str:
        if name != "container_image":
            return ""
        return container_image.LookupModule().run(list(terms), variables=variables)[0]

    jinja = Environment(
        undefined=ChainableUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    jinja.filters["bool"] = bool
    overlay = jinja.from_string(read_text(str(OVERLAY))).render(
        application_id=ROLE, lookup=lookup
    )
    return load_yaml_str(overlay)["services"][service]["image"]


class TestTheBusRunsThroughTheBackup(unittest.TestCase):
    def test_baudolo_copies_the_bus_volume_without_stopping_redis(self) -> None:
        self.enterContext(
            mock.patch.object(lookup_loader, "get", side_effect=nested_lookup)
        )
        for play in PLAYS:
            with self.subTest(mode=play["DEPLOYMENT_MODE"]):
                running = deployed_image("redis", play)
                live = baudolo_list("backup_image", ["stop_required", False], play)
                skipped = baudolo_list("backup_volume", [], play)

                with (
                    mock.patch.object(policy, "get_image_info", return_value=running),
                    mock.patch.object(policy, "is_swarm_task", return_value=False),
                ):
                    self.assertFalse(
                        policy.requires_stop(["bigbluebutton-redis-1"], live)
                    )
                self.assertNotIn(APPLICATION["volumes"]["redis"]["name"], skipped)


if __name__ == "__main__":
    unittest.main()
