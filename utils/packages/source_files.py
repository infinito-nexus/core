from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.packages.facts import distribution_and_family
from utils.packages.registry import build_registry, project_root_from_env, resolve
from utils.packages.signed_source import YUM_SOURCE_DIR, signed_source_calls

if TYPE_CHECKING:
    from pathlib import Path

    from utils.packages.calls import ModuleCall


def source_files(
    package_id: str, facts: dict[str, Any], project_root: Path | None = None
) -> list[str]:
    """
    Args:
        package_id: a package whose entry registers a signed source of its own.
        facts: the ``ansible_facts`` of the host.
        project_root: repository root holding the package registry.

    Returns:
        the key file and the source file the install of the package wrote.
    """
    declaration = build_registry(project_root or project_root_from_env())[package_id]
    spec = resolve(declaration, *distribution_and_family(facts))
    return [_written(call) for call in signed_source_calls(spec.repo)]


def _written(call: ModuleCall) -> str:
    if "dest" in call.args:
        return call.args["dest"]
    return f"{YUM_SOURCE_DIR}/{call.args['name']}.repo"
