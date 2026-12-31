from __future__ import annotations

from typing import Any
from unittest.mock import patch

from utils.cache.yaml import dump_yaml_str, load_yaml_all_str, load_yaml_str

from . import _translate
from ._render import render


def _kept_inside(service: dict[str, Any]) -> None:
    """
    Args:
        service: a service of a Compose document, changed in place. A port that is
            published on every address stays open inside only.

    Raises:
        KeyError: the service publishes no port.
    """
    published = {port: str(port).split(":") for port in service.pop("ports")}
    service["ports"] = [port for port, parts in published.items() if len(parts) > 2]
    service["expose"] = [
        *service.get("expose", ()),
        *(parts[-1] for parts in published.values() if len(parts) == 2),
    ]


def unpublished(job: tuple[str, int], service: str) -> tuple[list[dict[str, Any]], str]:
    """
    Args:
        job: the role and the index of its variant.
        service: the service that publishes a port on every address.

    Returns:
        The manifests of the role with that port open inside only, and why it is
        refused even so.

    Raises:
        KeyError: the service publishes no port.
    """

    def without_the_port(
        asked: tuple[str, int],
    ) -> tuple[str, int, dict[str, Any]]:
        role, variant, result = render(asked)
        model = load_yaml_str(result["text"])
        _kept_inside(model["services"][service])
        return role, variant, {**result, "text": dump_yaml_str(model)}

    with patch.object(_translate, "render", without_the_port):
        _, text, refused = _translate.translate(job)
    return list(load_yaml_all_str(text)), refused
