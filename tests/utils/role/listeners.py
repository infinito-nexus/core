from __future__ import annotations

import re
from typing import Any

from jinja2 import ChainableUndefined, Environment, FunctionLoader, select_autoescape

from tests.utils import PROJECT_ROOT
from utils.cache.files import read_text

LISTEN = re.compile(r"^\s*listen\s+(?P<target>[^\s;]+)", re.MULTILINE)


def render_template(template: str, *, kernel_ipv6: bool, **variables: Any) -> str:
    """Args:
        template: the path of the template below the repository.
        kernel_ipv6: the ``NETWORK_KERNEL_IPV6`` of the host.
        variables: what else the template reads; everything left out is empty.

    Returns:
        The rendered template alone, every template it includes left empty.
    """
    env = Environment(
        loader=FunctionLoader(
            lambda name: read_text(str(PROJECT_ROOT / name)) if name == template else ""
        ),
        undefined=ChainableUndefined,
        autoescape=select_autoescape(default_for_string=False, default=False),
        trim_blocks=True,
    )
    env.filters["bool"] = bool
    context = {"lookup": lambda *_terms, **_options: "", **variables}
    return env.get_template(template).render(NETWORK_KERNEL_IPV6=kernel_ipv6, **context)


def listen_targets(rendered: str) -> list[str]:
    """Args:
        rendered: an nginx configuration.

    Returns:
        The address or port of every ``listen`` directive, in order.
    """
    return [match["target"] for match in LISTEN.finditer(rendered)]
