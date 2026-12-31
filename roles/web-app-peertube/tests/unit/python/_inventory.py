from __future__ import annotations

import functools
from typing import TYPE_CHECKING, Any

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import filter_loader
from ansible.template import Templar, trust_as_template
from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

if TYPE_CHECKING:
    from collections.abc import Mapping

    from jinja2 import BaseLoader

APP = "web-app-peertube"
ROLE = PROJECT_ROOT / "roles" / APP
COMMIT = "0123456789abcdef0123456789abcdef01234567"
REPOSITORY = "https://git.example/peertube.git"
FORK_MIGRATION = 1225

UPSTREAM: dict[str, Any] = {"version": "v9.0.1"}
FORK_IMAGE: dict[str, Any] = {
    "image": "registry.example/fork/peertube",
    "version": "v9.0.1-audio-tracks",
    "fork": {"migration_version": FORK_MIGRATION},
}
FORK_BUILD: dict[str, Any] = {
    "version": "v9.0.1",
    "custom": True,
    "fork": {
        "repository": REPOSITORY,
        "commit": COMMIT,
        "migration_version": FORK_MIGRATION,
    },
}

filter_loader.add_directory(str(PROJECT_ROOT / "plugins/filter"))
filter_loader.add_directory(str(ROLE / "filter_plugins"))


@functools.cache
def role_file(relative: str) -> Any:
    """
    Args:
        relative: a YAML file below the role.

    Returns:
        Its content, with every string trusted as a template.
    """
    return DataLoader().load_from_file(str(ROLE / relative), trusted_as_template=True)


def render(template: str, peertube: Mapping[str, Any], **facts: Any) -> Any:
    """
    Args:
        template: the Jinja text to render in the role's variable scope.
        peertube: what the inventory sets below ``services.peertube``.
        facts: further variables, such as registered results. They win over
            the ones this function sets.

    Returns:
        The rendered value.
    """
    variables = {
        **role_file(ROLE_FILE_VARS_MAIN),
        "application_id": APP,
        "group_names": [APP],
        "inventory_hostname": "web-1",
        "applications": {APP: {"services": {"peertube": dict(peertube)}}},
        "playbook_dir": str(PROJECT_ROOT),
        **facts,
    }
    return Templar(loader=DataLoader(), variables=variables).template(
        trust_as_template(template)
    )


def with_fork(peertube: Mapping[str, Any], **fork: Any) -> dict[str, Any]:
    """
    Args:
        peertube: what the inventory sets below ``services.peertube``.
        fork: the keys to set below its ``fork``.

    Returns:
        The inventory with those keys, the others unchanged.
    """
    return {**peertube, "fork": {**peertube["fork"], **fork}}


def environment(loader: BaseLoader) -> Environment:
    """
    Args:
        loader: where the includes of the template come from.

    Returns:
        A Jinja environment that renders text files the way Ansible does.
    """
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        loader=loader,
    )
    env.filters["bool"] = bool
    return env


def tasks(relative: str, module: str) -> list[dict[str, Any]]:
    """
    Args:
        relative: a task file below the role.
        module: the module the wanted tasks run.

    Returns:
        The tasks of that file that run the module, in their order.
    """
    return [entry for entry in role_file(relative) if module in entry]


def task(relative: str, module: str) -> dict[str, Any]:
    """
    Args:
        relative: a task file below the role.
        module: the module the wanted task runs.

    Returns:
        The one task of that file that runs the module.
    """
    [found] = tasks(relative, module)
    return found
