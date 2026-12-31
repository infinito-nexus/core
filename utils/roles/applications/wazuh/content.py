from __future__ import annotations

from typing import TYPE_CHECKING, Any

from utils.cache.yaml import load_yaml_any
from utils.roles.applications.wazuh.monitoring import WATCHER

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

FOLDER = "files/wazuh"
KINDS = ("decoders", "rules")
LISTS = ("monitors", "samples")
RUNBOOKS = "runbooks"


def files_of(folder: Path, suffix: str) -> dict[str, Path]:
    """
    Args:
        folder: ``decoders``, ``rules`` or ``runbooks`` of a role.
        suffix: what its files end in.

    Returns:
        The files by their name, the path below ``folder`` without the suffix,
        such as ``container/shell``.
    """
    return {
        path.relative_to(folder).with_suffix("").as_posix(): path
        for path in sorted(folder.rglob(f"*{suffix}"))
    }


def page_of(folder: Path, name: str) -> Path:
    """
    Args:
        folder: the ``files/wazuh/`` of a role.
        name: the name of a rule or a monitor.

    Returns:
        The page that says what to do about it.
    """
    return folder / RUNBOOKS / f"{name}.md"


def _integration(folder: Path) -> dict[str, Any]:
    raw = load_yaml_any(str(folder / "integration.yml"))
    return {
        "category": raw["category"],
        "metadata": {"title": raw["title"], "description": raw["description"]},
    }


def integration_of(role: str, roles_dir: Path) -> dict[str, Any]:
    """
    Args:
        role: a role with a ``files/wazuh/``.
        roles_dir: the ``roles/`` directory of a checkout.

    Returns:
        ``category`` and ``metadata`` of the integration its content belongs to.
    """
    folder = roles_dir / role / FOLDER
    own = (folder / "integration.yml").is_file()
    return _integration(folder if own else roles_dir / WATCHER / FOLDER)


def _rule(path: Path, title: str, page: str) -> dict[str, Any]:
    """
    Args:
        path: the file of the rule.
        title: the integration it belongs to.
        page: the address of its page, empty for none.

    Returns:
        The rule with what every rule needs.
    """
    raw = load_yaml_any(str(path))
    metadata = {**raw["metadata"], **({"documentation": page} if page else {})}
    return {
        "status": "stable",
        **raw,
        "metadata": metadata,
        "logsource": {"product": title},
    }


def content_of(
    roles: Iterable[str], roles_dir: Path, pages: str = ""
) -> list[dict[str, Any]]:
    """
    Args:
        roles: the roles whose ``files/wazuh/`` counts.
        roles_dir: the ``roles/`` directory of a checkout.
        pages: the address ``roles_dir`` is published under. A rule names its
            page below it.

    Returns:
        The integrations of the Content Manager, sorted by title, each with its
        ``decoders``, ``rules``, ``monitors`` and ``samples``. A role without an
        ``integration.yml`` adds to the one of
        :data:`~utils.roles.applications.wazuh.monitoring.WATCHER`.

    Raises:
        ValueError: two roles describe one integration differently.
    """
    found: dict[str, dict[str, Any]] = {}
    for role in sorted(set(roles)):
        folder = roles_dir / role / FOLDER
        if not folder.is_dir():
            continue
        integration = integration_of(role, roles_dir)
        title = integration["metadata"]["title"]
        held = found.setdefault(
            title, {**integration, **{kind: [] for kind in (*KINDS, *LISTS)}}
        )
        if any(held[key] != value for key, value in integration.items()):
            raise ValueError(f"{role} describes the integration {title} differently")
        held["decoders"] += [
            load_yaml_any(str(path))
            for path in files_of(folder / "decoders", ".yml").values()
        ]
        for name, path in files_of(folder / "rules", ".yml").items():
            page = page_of(folder, name)
            place = page.relative_to(roles_dir.parent).as_posix()
            address = f"{pages}/{place}" if pages and page.is_file() else ""
            held["rules"].append(_rule(path, title, address))
        for name in LISTS:
            listed = folder / f"{name}.yml"
            if listed.is_file():
                held[name] += load_yaml_any(str(listed))
    return [found[title] for title in sorted(found)]
