"""Render one role's compose template offline, in kubernetes mode and one variant."""

from __future__ import annotations

import copy
import tempfile
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import filter_loader, lookup_loader, test_loader
from ansible.template import Templar, trust_as_template

from utils import PROJECT_ROOT
from utils.cache.applications import get_application_defaults
from utils.cache.files import read_text
from utils.cache.reset import _reset_rendered_caches_for_tests
from utils.cache.variants import get_variants, with_variants
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SECRETS, ROLE_FILE_TEMPL_COMPOSE

ROLES = PROJECT_ROOT / "roles"
HOSTS = ("n1", "n2", "n3")
LEFT_OUT = (
    "svc-ai-robot",
    "svc-net-tor",
    "svc-net-wireguard",
    "svc-storage-nfs",
    "svc-swarm-",
)
RUNTIME = load_yaml(str(Path(__file__).with_name("runtime.yml")))

lookup_loader.add_directory(str(PROJECT_ROOT / "plugins/lookup"))
filter_loader.add_directory(str(PROJECT_ROOT / "plugins/filter"))
test_loader.add_directory(str(PROJECT_ROOT / "plugins/test"))
for _loader, _kind in (
    (lookup_loader, "lookup"),
    (filter_loader, "filter"),
    (test_loader, "test"),
):
    for _directory in sorted(ROLES.glob(f"*/{_kind}_plugins")):
        _loader.add_directory(str(_directory))


def jobs() -> list[tuple[str, int]]:
    """
    Returns:
        One ``(role, variant)`` per variant of every role with a compose
        template, sorted by variant; a role without variants has variant 0.
    """
    available = get_variants(roles_dir=ROLES, readonly=True)
    roles = [
        path.name
        for path in ROLES.iterdir()
        if (path / ROLE_FILE_TEMPL_COMPOSE).is_file()
    ]
    return sorted(
        (
            (role, index)
            for role in roles
            for index in range(max(1, len(available.get(role) or [])))
        ),
        key=lambda job: (job[1], job[0]),
    )


def _trusted(value: Any) -> Any:
    if isinstance(value, str):
        return trust_as_template(value)
    if isinstance(value, Mapping):
        return {key: _trusted(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_trusted(item) for item in value]
    return value


def _layer(paths: list[Path]) -> dict[str, Any]:
    loaded: dict[str, Any] = {}
    for path in paths:
        if path.is_file():
            data = load_yaml_any(str(path), default_if_missing={})
            if isinstance(data, Mapping):
                loaded.update({key: _trusted(item) for key, item in data.items()})
    return loaded


def _credentials(role: str) -> dict[str, str]:
    path = ROLES / role / ROLE_FILE_META_SECRETS
    data = load_yaml_any(str(path), default_if_missing={}) if path.is_file() else {}
    declared = data.get("credentials") if isinstance(data, Mapping) else None
    return {key: f"fixture-{key}" for key in declared or {}}


@lru_cache(maxsize=1)
def _applications(variant: int) -> dict[str, Any]:
    """
    Args:
        variant: the round of a matrix deploy, in which every role takes its
            variant of that index, or variant 0 when it has fewer.

    Returns:
        The configuration of every role. The roles of one round share it, and
        with it the caches filled from it.
    """
    _reset_rendered_caches_for_tests()
    available = get_variants(roles_dir=ROLES, readonly=True)
    merged = with_variants(
        get_application_defaults(roles_dir=ROLES),
        available,
        {
            role: variant if variant < len(options) else 0
            for role, options in available.items()
        },
    )
    applications = {key: copy.deepcopy(value) for key, value in merged.items()}
    for name, config in applications.items():
        secrets = dict(config.get("secrets") or {})
        secrets["credentials"] = {
            **(secrets.get("credentials") or {}),
            "sso_proxy_cookie_secret": "fixture-sso",
            **_credentials(name),
        }
        config["secrets"] = secrets
    return applications


def _variables(role: str, variant: int) -> dict[str, Any]:
    names = sorted(path.name for path in ROLES.iterdir() if path.is_dir())
    groups = {name: ["n1"] for name in names if not name.startswith(LEFT_OUT)}
    facts, networks = RUNTIME["facts"], RUNTIME["networks"]
    return {
        **_layer(sorted((PROJECT_ROOT / "group_vars/all").glob("*.yml"))),
        **_layer(
            [
                ROLES / name / part / "main.yml"
                for name in ("sys-svc-container", "sys-svc-compose", role)
                for part in ("defaults", "vars")
            ]
        ),
        **_trusted(RUNTIME["variables"]),
        "applications": _applications(variant),
        "application_id": role,
        "groups": groups,
        "group_names": list(groups),
        "hostvars": {
            host: {"ansible_facts": facts, "networks": networks} for host in HOSTS
        },
        "ansible_facts": facts,
        "inventory_hostname": HOSTS[0],
        "networks": networks,
        "defaults_networks": networks,
        "compose_repository_path": f"/opt/compose/{role}/services/repository/",
        "playbook_dir": str(PROJECT_ROOT),
        "role_path": str(ROLES / role),
        "ansible_search_path": [
            str(ROLES / role),
            str(ROLES / role / "templates"),
            str(PROJECT_ROOT),
        ],
        "DEPLOYMENT_MODE": "kubernetes",
    }


def render(job: tuple[str, int]) -> tuple[str, int, dict[str, str]]:
    """
    Args:
        job: the role and the index of its variant.

    Returns:
        The job and ``{"text": <compose document>}``, or ``{"error": <reason>}``
        when a lookup or the template refuses.
    """
    role, variant = job
    with tempfile.TemporaryDirectory() as scratch:
        source = Path(scratch) / "compose.yml.j2"
        source.write_text(
            "#jinja2: lstrip_blocks: True\n"
            + read_text(str(ROLES / role / ROLE_FILE_TEMPL_COMPOSE))
        )
        templar = Templar(loader=DataLoader(), variables=_variables(role, variant))
        try:
            text = templar.template(
                trust_as_template(f"{{{{ lookup('template', '{source}') }}}}")
            )
        except Exception as exc:
            reason: BaseException = exc
            while reason.__cause__ is not None:
                reason = reason.__cause__
            return role, variant, {"error": f"{type(reason).__name__}: {reason}"}
    return role, variant, {"text": str(text)}
